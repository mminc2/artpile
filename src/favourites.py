"""The files with a heart."""
import logging

from engine import History


class Favourites:
    def __init__(self, db_path):
        self.db_path = db_path
        self.watchers = []           # called after every change
        self.ids = set()
        try:
            h = History(db_path)
            try:
                self.ids = h.favourite_ids()
            finally:
                h.close()
        except Exception as e:
            logging.warning("Favourites unavailable: %s", e)

    @staticmethod
    def _id(file):
        return file.key.split("_")[0]

    def has(self, file):
        return self._id(file) in self.ids

    def toggle(self, file):
        self.set([file], not self.has(file))

    def set(self, files, on):
        """Adds files to the favorites, or takes them off."""
        files = [file for file in files if self.has(file) != on]
        try:
            h = History(self.db_path)
            try:
                h.set_favourites(on, [(self._id(f), f.key, f.path, f.source or f.url, f.creator) for f in files])
            finally:
                h.close()
        except Exception as e:
            logging.warning("Could not save the favorites: %s", e)
            return
        (self.ids.update if on else self.ids.difference_update)(self._id(file) for file in files)
        for watcher in list(self.watchers):
            watcher()
