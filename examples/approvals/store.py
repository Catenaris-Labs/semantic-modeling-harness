"""The code under test: two approval stores."""
from collections import Counter


class ApprovalStore:
    def __init__(self):
        self._approved = set()

    def grant(self, tool):
        self._approved.add(tool)

    def revoke(self, tool):
        self._approved.discard(tool)

    def allows(self, tool):
        return tool in self._approved


class CountingApprovalStore:
    """A realistic bug: grants are counted, so one revoke does not undo two grants."""

    def __init__(self):
        self._grants = Counter()

    def grant(self, tool):
        self._grants[tool] += 1

    def revoke(self, tool):
        if self._grants[tool] > 0:
            self._grants[tool] -= 1

    def allows(self, tool):
        return self._grants[tool] > 0
