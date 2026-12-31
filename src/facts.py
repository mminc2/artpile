"""Finds out about many files at once, in the background: when they were posted, and their dimensions."""
import logging
import os
import queue
import threading
import time
from urllib.parse import quote

from PIL import Image

from engine import IMAGES_API, History, likes_of, posted

AT_ONCE = 100                       # the most Civitai answers for a list of files
ASKING = 4                          # questions at the same time
WORTH_LISTING = 20                  # files of one creator from which on their whole list is read
MARGIN = 86400
FRESH = 7 * 86400                   # likes older than this are asked again


def post_dates(connect, db_path, ids, tell, wanted):
    """Finds when files were posted, from the records first.

    Asked about certain files, Civitai says when they were uploaded, which is mostly just before they were
    posted, but can be months. Only its list of a creator's files has the date they were posted, so that is
    read next, as far back as needed. For creators with only a few of the files the first date has to do.

    tell({id: when, 0 = Civitai doesn't have it}, steps) is called with parts of the answer. There are two
    steps for each file. wanted() turns False when the answers are no longer needed."""
    history = History(db_path)
    try:
        known = history.post_dates(ids)
        # A number that is too large isn't Civitai's, and would make it refuse the whole question
        known.update((i, 0) for i in ids if i not in known and int(i) >= 2 ** 31)
        if known:
            tell(known, 2 * len(known))
        missing = [i for i in ids if i not in known]
        uploaded, creators, stats = {}, {}, []
        jobs = [missing[start:start + AT_ONCE] for start in range(0, len(missing), AT_ONCE)]
        for part, found in _spread(jobs, lambda part, stop: _ask(connect, part, stop, stats.append), wanted):
            while stats:
                history.save_likes(stats.pop())
            if found is None:
                continue
            for i in part:
                when, creator = found.get(i, (0, ""))
                if when:
                    uploaded[i] = when
                    creators.setdefault(creator, []).append(i)
            tell({i: found.get(i, (0, ""))[0] for i in part}, 2 * len(part) - len(found))
        few = [i for part in creators.values() if len(part) < WORTH_LISTING for i in part]
        history.save_post_dates({i: uploaded[i] for i in few})
        tell({}, len(few))
        jobs = [(creator, part) for creator, part in creators.items() if len(part) >= WORTH_LISTING]
        for (_creator, _part), found in _spread(
                jobs, lambda job, stop: _list(connect, job[0], {i: uploaded[i] for i in job[1]}, stop), wanted):
            if found:
                history.save_post_dates(found)
                tell(found, len(found))
    finally:
        history.close()


def _spread(jobs, work, wanted):
    """Does the jobs on a few threads. Yields (job, answer) for every answer. work gives answers one by one."""
    waiting, answers, stop = queue.Queue(), queue.Queue(), threading.Event()
    for job in jobs:
        waiting.put(job)

    def run():
        try:
            while not stop.is_set():
                job = waiting.get_nowait()
                for answer in work(job, stop):
                    answers.put((job, answer))
        except queue.Empty:
            pass
        finally:
            answers.put(None)
    running = min(ASKING, len(jobs))
    for _ in range(running):
        threading.Thread(target=run, daemon=True).start()
    try:
        while running and wanted():
            try:
                answer = answers.get(timeout=0.5)
            except queue.Empty:
                continue
            if answer is None:
                running -= 1
            else:
                yield answer
    finally:
        stop.set()


def _get(connect, url, stop):
    """One answer from Civitai, or None."""
    for wait in (2, 6, 0):
        try:
            response = connect().get(url)
            if response.status_code == 200:
                return response.json()
            problem = f"HTTP {response.status_code}"
        except Exception as e:
            problem = e
        if stop.wait(wait):
            break
    logging.info("No post dates from %s: %s", url[:120], problem)
    return None


def _dates(data):
    return {str(item.get("id")): (posted(item).timestamp(), item.get("username") or "")
            for item in data.get("items") or [] if posted(item)}


def _ask(connect, ids, stop, keep):
    """Yields {id: (when uploaded, creator)} once, or None."""
    data = _get(connect, f"{IMAGES_API}?ids={','.join(ids)}&limit={AT_ONCE}&nsfw=X", stop)
    if data:
        keep(data.get("items") or [])
    yield None if data is None else {i: found for i, found in _dates(data).items() if i in ids}


def likes(connect, db_path, ids, tell, wanted):
    """Finds the likes and hearts of files. tell({id: (likes, hearts), () = Civitai doesn't have it}, files) is
    called with parts of the answer."""
    history = History(db_path)
    try:
        known = history.likes(ids)
        done = {i: found for i, (found, seen) in known.items() if time.time() - seen < FRESH}
        done.update((i, ()) for i in ids if int(i) >= 2 ** 31)
        if done:
            tell(done, len(done))
        missing = [i for i in ids if i not in done]
        jobs = [missing[start:start + AT_ONCE] for start in range(0, len(missing), AT_ONCE)]

        def ask(part, stop):
            yield _get(connect, f"{IMAGES_API}?ids={','.join(part)}&limit={AT_ONCE}&nsfw=X", stop)
        for part, data in _spread(jobs, ask, wanted):
            if data is None:  # what was seen earlier is better than nothing
                tell({i: known[i][0] for i in part if i in known}, len(part))
                continue
            items = data.get("items") or []
            history.save_likes(items)
            found = {str(item.get("id")): likes_of(item) or () for item in items}
            tell({i: found.get(i, ()) for i in part}, len(part))
    finally:
        history.close()


def _list(connect, creator, uploaded, stop):
    """Reads a creator's list, newest first. Yields {id: when posted} for each page, and the dates
    of the upload at the end for files that aren't in the list."""
    left, seen = dict(uploaded), set()
    url = f"{IMAGES_API}?username={quote(creator)}&limit=200&nsfw=X&sort=Newest"
    while url and url not in seen and left and not stop.is_set():
        seen.add(url)
        data = _get(connect, url, stop)
        if data is None:
            return  # what is left is asked again another time
        page = _dates(data)
        yield {i: when for i, (when, _creator) in page.items() if left.pop(i, None)}
        # Nothing is posted before it is uploaded, so the rest can't be further down
        if page and left and min(when for when, _creator in page.values()) < min(left.values()) - MARGIN:
            break
        url = (data.get("metadata") or {}).get("nextPage")
    if not stop.is_set():
        yield left


def dimensions(db_path, files, tell, wanted, video_dimensions):
    """files: [(key, path, is_video, size in bytes)]. Tells {key: (width, height)}
    in parts, with how many files that were, from the records first.
    (0, 0) = can't be read."""
    history = History(db_path)
    try:
        known = history.dimensions({path: size for _key, path, _is_video, size in files})
        if known:
            tell({key: known[path] for key, path, _is_video, _size in files if path in known}, len(known))
        found, rows, told = {}, [], time.monotonic()

        def report():
            history.save_dimensions(rows)
            tell(found, len(found))
        for key, path, is_video, size in sorted((f for f in files if f[1] not in known), key=lambda f: f[1]):
            if not wanted():
                break
            found[key] = width, height = _measure(path, is_video, video_dimensions)
            if width:
                rows.append((path, size, width, height))
            if time.monotonic() - told > 1:
                report()
                found, rows, told = {}, [], time.monotonic()
        report()
    finally:
        history.close()


def _measure(path, is_video, video_dimensions):
    try:
        if is_video:
            return video_dimensions(path)
        with Image.open(path) as image:
            width, height = image.size
            # Asking a PNG would read all of it
            if (image.format != "PNG" or "exif" in image.info) and image.getexif().get(0x0112, 1) >= 5:
                width, height = height, width
            return width, height
    except Exception as e:
        logging.info("No dimensions for %s: %s", os.path.basename(path), e)
        return 0, 0
