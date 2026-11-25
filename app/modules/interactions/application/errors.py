class VideoReactionLimitError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"A user can only react {limit} times to the same video")
        self.limit = limit
