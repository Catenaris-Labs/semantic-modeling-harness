"""The code under test: three ways to pick an agent for a call."""


def pick_lowest(busy, reserved):
    """The lowest-numbered free agent."""
    for k, b in enumerate(busy):
        if not b and k != reserved:
            return k
    return None


def pick_highest(busy, reserved):
    """The highest-numbered free agent. Just as correct, but a different answer."""
    for k in reversed(range(len(busy))):
        if not busy[k] and k != reserved:
            return k
    return None


def pick_buggy(busy, reserved):
    """A realistic bug: forgets that the reserved agent is not available."""
    for k, b in enumerate(busy):
        if not b:
            return k
    return None
