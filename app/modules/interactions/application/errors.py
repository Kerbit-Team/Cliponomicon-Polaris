class VideoReactionLimitError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"A user can only react {limit} times to the same video")
        self.limit = limit


class ClipNotFoundError(Exception):
    """No such clip (views; B-070)."""


class ClipNotVisibleError(Exception):
    """The ACL, or a temporary link, does not let the actor see the clip or do that on it (B-070, B-071)."""
