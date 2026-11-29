

class VideoNotFoundError(Exception):
    pass


class VideoPermissionError(Exception):
    pass




class UnknownCatalogReferencesError(Exception):
    """A clip names categories or tags that do not exist (B-004, B-106); the route answers 422 with them."""

    def __init__(self, category_ids: list, tag_ids: list) -> None:
        super().__init__("Unknown categories or tags")
        self.category_ids = category_ids
        self.tag_ids = tag_ids


def check_catalog_references(catalog, category_ids, tag_ids) -> None:
    """Raise ``UnknownCatalogReferencesError`` if any id is unknown; ``catalog`` None checks nothing."""
    if catalog is None or not (category_ids or tag_ids):
        return
    unknown_categories, unknown_tags = catalog.unknown(list(category_ids or []), list(tag_ids or []))
    if unknown_categories or unknown_tags:
        raise UnknownCatalogReferencesError(unknown_categories, unknown_tags)
