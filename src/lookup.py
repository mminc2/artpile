"""Which models, LoRAs and so on a file was made with, according to Civitai.

For many files Civitai's list is empty, although it does know the answer: it can tell whether
a file belongs to one certain model. So the likely models are asked about one by one."""
import logging
import re
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin

import httpx

from engine import (History, embedded_names, extract_meta, file_stem, named_resources, resources, save_resources,
                    tag_names)

KINDS = {"Checkpoint": "Model", "LORA": "LoRA", "LoCon": "LyCORIS", "TextualInversion": "Embedding",
         "MotionModule": "Motion module"}
GUESS = " (name may not be exact)"  # after the kind, when the name was worked out from other files


def _files(version):
    return {file_stem(f.get("name")).lower() for f in version.get("files") or [] if isinstance(f, dict)}


def _resource(version, model, model_id, weight=None):
    return (KINDS.get(model.get("type"), model.get("type") or "Resource"),
            ", ".join(str(t) for t in (model.get("name"), version.get("name")) if t), weight,
            f"https://civitai.com/models/{model_id}?modelVersionId={version['id']}")


def _as_query(name):
    return quote(re.sub(r"[_\-]+", " ", name))


def _checkpoints(base):
    return [f"baseModels={quote(base)}&types=Checkpoint&sort=Most%20Downloaded&limit=10", f"query={quote(base)}&limit=6"]


def _in_order(found):
    order = {"Model": 0, "LoRA": 1}
    return sorted(found, key=lambda r: (order.get(r[0].replace(GUESS, ""), 2), r[1].lower()))


def _add_named(found, files, named):
    """Adds what only the file's own settings mention."""
    known = {row[0].replace(GUESS, "") for row in found.values()}
    for kind, name, weight in named:
        if name.lower() not in files and (kind != "Model" or "Model" not in known):
            found[kind, name] = (kind, name, weight, None)


class Asker:
    """Asks Civitai for one look-up. The problem is set when an answer didn't come."""

    def __init__(self, finder):
        self.finder, self.client, self.problem = finder, finder.connect(), False

    def __call__(self, path, keep=True):
        finder = self.finder
        if path in finder.known:
            return finder.known[path]
        for wait in finder.waits:
            while finder.paused() and not finder.closing():
                time.sleep(0.3)
            if finder.closing():
                break
            try:
                response = self.client.get("https://civitai.com/api/v1/" + path)
                if response.status_code in (200, 404):
                    answer = response.json() if response.status_code == 200 else None
                    if answer and path.startswith("model-versions/"):  # the rest is long and not needed
                        answer = {k: answer.get(k) for k in ("id", "modelId", "name", "model", "files")}
                        answer["files"] = [{"name": f.get("name")} for f in answer["files"] or [] if isinstance(f, dict)]
                    if keep:
                        finder.known[path] = answer
                    return answer
            except (httpx.HTTPError, ValueError):
                pass
            time.sleep(wait)
        self.problem = True
        return None

    def items(self, path):
        return (self(path, False) or {}).get("items") or []


class Finder:
    def __init__(self, connect, closing, paused=lambda: False, waits=(1, 3, 0)):
        """connect() gives the connection, closing() tells whether the program is closing."""
        self.connect, self.closing, self.paused, self.waits = connect, closing, paused, waits
        self.known = {}              # answers from Civitai
        self.common = {}             # what a creator or base model often uses: version numbers

    # -- one file
    def look_up(self, file, meta, wanted=lambda: True, early=lambda tags: None):
        """Returns ([(kind, title, weight, page)], whether Civitai couldn't be reached, tags).
        The tags are None when Civitai doesn't list the file, the list when it is no longer wanted.
        early(tags) is called when the rest takes longer."""
        ask = Asker(self)
        tags = linked = None
        image_id = file.key.split("_")[0]
        # Civitai often recognises more than the file's own settings mention
        data = ask(f"images?imageId={image_id}&nsfw=X&withMeta=true&withTags=true") or {}
        for item in data.get("items") or []:
            if str(item.get("id")) == image_id:
                tags = tag_names(item)
                # Without a base model Civitai recognised nothing. With one, an empty list isn't the truth.
                linked = item if item.get("baseModel") and not item.get("modelVersionIds") else None
                meta = {**meta, **extract_meta(item), "modelVersionIds": item.get("modelVersionIds") or []}
        with ThreadPoolExecutor(4) as pool:
            found, files, listed = self._listed(ask, pool, meta)
        named = named_resources(meta)
        if linked:
            early(tags)
            more = self._search_linked(ask, file, image_id, linked, named, found, files, wanted)
            if more is None:
                return None, ask.problem, tags
            found.update(more)
        if not ask.problem and not listed:
            _add_named(found, files, named)
        return _in_order(found.values()), ask.problem, tags

    @staticmethod
    def _listed(ask, pool, meta):
        """What Civitai's own list and the file's hashes lead to: ({version: resource}, file names, any at all)."""
        listed = resources(meta)
        paths = [f"model-versions/{version}" if version else f"model-versions/by-hash/{value}"
                 for version, value, _name, _weight in listed]
        found, files = {}, set()
        for (_version, _value, _name, weight), answer in zip(listed, list(pool.map(ask, paths))):
            if not isinstance(answer, dict) or not answer.get("id") or not answer.get("modelId"):
                continue
            files.update(_files(answer))
            old = found.get(answer["id"])
            found[answer["id"]] = _resource(answer, answer.get("model") or {}, answer["modelId"],
                                            old[2] if old and old[2] is not None else weight)
        return found, files, bool(listed)

    def _often_used(self, ask, pool, creator, base):
        """Version numbers seen with this creator and this base model, the likeliest first."""
        def count(name, queries):
            if name not in self.common:
                pages = list(pool.map(lambda q: ask(f"images?{q}&nsfw=X&limit=200", False), queries))
                if None in pages:
                    return []
                files = {i["id"]: i for page in pages for i in page.get("items") or []}.values()
                seen = Counter(v for i in files if i.get("baseModel") == base for v in set(i.get("modelVersionIds") or []))
                self.common[name] = [v for v, _n in seen.most_common()]
            return self.common[name]

        mine = count((creator, base), [f"username={quote(creator)}&sort={sort}" for sort in (
            "Newest", "Most%20Reactions")]) if creator else []
        everyone = count(base, [f"baseModels={quote(base)}&sort={sort}" for sort in (
            "Most%20Reactions", "Most%20Reactions&period=Month", "Newest", "Most%20Collected", "Most%20Comments")])
        return list(dict.fromkeys(mine[:60] + everyone))[:200]

    def _search_linked(self, ask, file, image_id, item, named, known, files, wanted):
        """For a file whose list Civitai leaves empty: asks about every likely model.
        Returns {version: resource}, or None when the file is no longer wanted."""
        left, base, found = False, item["baseModel"], {}
        weights = {name.lower(): weight for _kind, name, weight in named}
        inside = embedded_names(file.path)

        def linked(what, number):
            nonlocal left
            if left or self.closing() or not wanted():
                left = True
                return False
            return bool(ask.items(f"images?imageId={image_id}&{what}={number}&nsfw=X&limit=1"))

        def add(version, model, model_id):
            mine = _files(version)
            files.update(mine)
            weight = next((weights[f] for f in mine if weights.get(f) is not None), None)
            found[version["id"]] = _resource(version, model, model_id, weight)
            checked.add(model_id)

        def search(queries):
            models = [m for m in self._models(ask, pool, queries) if m["id"] not in checked]
            checked.update(m["id"] for m in models)
            for model in [m for m, hit in zip(models, pool.map(lambda m: linked("modelId", m["id"]), models)) if hit]:
                versions = sorted(model["modelVersions"], key=lambda v: v.get("baseModel") != base)
                for i in range(0, len(versions), 6):
                    some = versions[i:i + 6]
                    fits = [v for v, hit in zip(some, pool.map(lambda v: linked("modelVersionId", v["id"]), some)) if hit]
                    for version in fits:
                        add(version, model, model["id"])
                    if fits:
                        break

        with ThreadPoolExecutor(6) as pool:
            checked = set()
            likely = [v for v in self._often_used(ask, pool, item.get("username"), base) if v not in known]
            hits = [v for v, hit in zip(likely, pool.map(lambda v: linked("modelVersionId", v), likely)) if hit]
            for number, version in zip(hits, pool.map(lambda v: ask(f"model-versions/{v}"), hits)):
                if version and version.get("modelId"):
                    add(version, version.get("model") or {}, version["modelId"])
                else:
                    found[number] = self._hidden_resource(ask, number, inside)
            # Rarer ones by the names in the file's settings and in the picture itself
            names = list(dict.fromkeys([name for _kind, name, _weight in named] + inside))
            search([f"query={_as_query(name)}&limit=3" for name in [n for n in names if n.lower() not in files][:8]])
            if not any(row[0] == "Model" for row in [*found.values(), *known.values()]):
                search(_checkpoints(base))
        return None if left else found

    @staticmethod
    def _models(ask, pool, queries):
        pages = pool.map(lambda q: ask.items(f"models?{q}&nsfw=true"), queries)
        return [m for m in {m["id"]: m for page in pages for m in page}.values() if m.get("modelVersions")]

    @staticmethod
    def _hidden_resource(ask, number, inside):
        """A model that Civitai's data no longer describes, for instance because it was taken offline.
        Its file name is the one in this picture that other files with the same model mention most."""
        page = f"https://civitai.com/model-versions/{number}"
        try:
            page = urljoin(page, ask.client.get(page, follow_redirects=False).headers.get("location") or "")
        except httpx.HTTPError:
            pass
        if not page.startswith("https://civitai.com/"):
            page = f"https://civitai.com/model-versions/{number}"
        model_id = re.search(r"/models/(\d+)", page)
        model = ask(f"models/{model_id[1]}", False) if model_id else None
        if model and model.get("name"):  # only this version is gone
            return KINDS.get(model.get("type"), model.get("type") or "Resource"), f"{model['name']}, older version", None, page
        kind, names = "Resource", Counter()
        for item in ask.items(f"images?modelVersionId={number}&withMeta=true&nsfw=X&limit=200"):
            meta = extract_meta(item)
            listed = meta.get("civitaiResources")
            for r in listed if isinstance(listed, list) else []:
                if isinstance(r, dict) and r.get("modelVersionId") == number and r.get("type"):
                    kind = {"lora": "LoRA", "checkpoint": "Model", "embed": "Embedding"}.get(str(r["type"]).lower(), kind)
            names.update({name.lower() for _kind, name, _weight in named_resources(meta)})
        best = max(inside, key=lambda name: names[name.lower()], default=None)
        if best and names[best.lower()] > 2:
            return kind + GUESS, best, None, page
        return kind, f"Name not public, version {number}", None, page

    # -- many files of one creator
    def look_up_all(self, creator, rows):
        """rows: [(key, path, base model, when posted, meta)]. Returns {key: resources}, or None when
        Civitai couldn't be reached. Asks which of the creator's files belong to a model, so the
        number of questions hardly grows with the number of files."""
        ask = Asker(self)
        ids = {int(key.split("_")[0]): key for key, *_rest in rows}
        start = min((posted for _key, _path, _base, posted, _meta in rows if posted), default="")
        linked = defaultdict(set)    # key -> version numbers
        empty = [row for row in rows if row[2] and not row[4].get("modelVersionIds")]
        inside = {key: embedded_names(path) for key, path, *_rest in empty}

        def files_with(what, number):
            """The keys of the files that Civitai links to one model or version."""
            keys, cursor, blank = set(), "", 0
            while not ask.problem:
                data = ask(f"images?username={quote(creator)}&{what}={number}&nsfw=X&sort=Newest&limit=200{cursor}", False) or {}
                items = data.get("items") or []
                keys.update(ids[i["id"]] for i in items if i["id"] in ids)
                blank = 0 if items else blank + 1
                following = (data.get("metadata") or {}).get("nextCursor")
                if not following or blank > 3 or items and min(str(i.get("createdAt") or "") for i in items) < start:
                    break
                cursor = f"&cursor={quote(str(following))}"
            return keys

        def check(versions):
            versions = [v for v in dict.fromkeys(versions) if v not in checked]
            checked.update(versions)
            hits = []
            for version, keys in zip(versions, pool.map(lambda v: files_with("modelVersionId", v), versions)):
                for key in keys:
                    linked[key].add(version)
                if keys:
                    hits.append(version)
            return hits

        with ThreadPoolExecutor(6) as pool:
            hidden, checked = {}, set()
            if empty:
                own = Counter(v for *_rest, meta in rows for v in meta.get("modelVersionIds") or [])
                likely = [v for v, _n in own.most_common(200)]
                for base, _n in Counter(row[2] for row in empty).most_common(4):
                    likely += self._often_used(ask, pool, creator, base)
                hits = check(likely)
                # Rarer ones by name, and a base model for the files that have none yet
                files, models = set(), set()
                for version in pool.map(lambda v: ask(f"model-versions/{v}"), hits):
                    if version:
                        files.update(_files(version))
                        models.update({version["id"]} if (version.get("model") or {}).get("type") == "Checkpoint" else ())
                names = Counter()
                for key, _path, _base, _posted, meta in empty:
                    names.update({n.lower() for n in [name for _k, name, _w in named_resources(meta)] + inside[key]} - files)
                queries = [f"query={_as_query(name)}&limit=3" for name, _n in names.most_common(40)]
                for base in {row[2] for row in empty if not linked[row[0]] & models}:
                    queries += _checkpoints(base)
                possible = self._models(ask, pool, queries)
                for model, keys in zip(possible, pool.map(lambda m: files_with("modelId", m["id"]), possible)):
                    if keys:
                        check([v["id"] for v in model["modelVersions"]])
            result = {}
            for key, _path, _base, _posted, meta in rows:
                named = named_resources(meta)
                weights = {name.lower(): weight for _kind, name, weight in named}
                found, files, listed = self._listed(ask, pool, meta)
                for number in linked[key]:
                    if number in found:
                        continue
                    version = ask(f"model-versions/{number}")
                    if version and version.get("modelId"):
                        mine = _files(version)
                        files |= mine
                        weight = next((weights[f] for f in mine if weights.get(f) is not None), None)
                        found[number] = _resource(version, version.get("model") or {}, version["modelId"], weight)
                    else:
                        if number not in hidden or hidden[number][1].startswith("Name not public") and inside.get(key):
                            hidden[number] = self._hidden_resource(ask, number, inside.get(key) or [])
                        found[number] = hidden[number]
                if ask.problem or self.closing():
                    return None
                if not listed:
                    _add_named(found, files, named)
                result[key] = _in_order(found.values())
        return result


class Filler(threading.Thread):
    """Saves the resources of new files from creators, in the background. The list of files is kept
    in the records, so what is left when the program closes is done the next time it runs."""

    def __init__(self, db_path, finder, tell):
        """tell(text, done) reports the progress."""
        super().__init__(daemon=True)
        self.db_path, self.finder, self.tell = db_path, finder, tell
        self.wake = threading.Event()
        self.wake.set()

    def run(self):
        while not self.finder.closing():
            if not self.wake.wait(0.5) or self.finder.paused():
                continue
            self.wake.clear()
            try:
                self._fill()
            except (OSError, sqlite3.Error, RuntimeError, KeyError, TypeError, ValueError) as e:
                if not self.finder.closing():
                    logging.exception("Couldn't fill in the resources: %s", e)
                    self.tell("", True)

    def _fill(self):
        history = History(self.db_path)
        saved = missed = 0
        try:
            waiting = history.to_look_up()
            left = sum(n for _creator, n in waiting)
            for creator, count in waiting:
                self.tell(f"Saving resources, {left:,} files to go ({creator})", False)
                left -= count
                while rows := history.look_up_rows(creator, 1000):
                    found = self.finder.look_up_all(creator, rows)
                    if self.finder.closing():
                        return
                    if found is None:
                        missed += count
                        break
                    for key, path, *_rest in rows:
                        try:
                            save_resources(self.db_path, key, creator, path, None, found[key])
                        except OSError as e:  # the text file is in use or read-only: the records have it
                            logging.warning("Couldn't add the resources to the text file of %s: %s", path, e)
                        history.looked_up(key)
                        saved += 1
                        if self.finder.closing():
                            return
        finally:
            history.close()
        if missed:
            self.tell("Couldn't reach Civitai for some resources. They are tried again after the next download.", True)
        elif saved:
            self.tell(f"Resources saved for {saved:,} new {'file' if saved == 1 else 'files'}.", True)
