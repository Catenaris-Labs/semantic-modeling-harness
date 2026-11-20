"""The code under test: a ring buffer used as a bounded queue."""


class RingBuffer:
    def __init__(self, capacity):
        self.buf = [None] * capacity
        self.head = 0       # index of the oldest item
        self.count = 0

    def push(self, x):
        if self.count == len(self.buf):
            raise OverflowError("full")
        self.buf[(self.head + self.count) % len(self.buf)] = x
        self.count += 1

    def pop(self):
        if self.count == 0:
            raise IndexError("empty")
        x = self.buf[self.head]
        self.head = (self.head + 1) % len(self.buf)
        self.count -= 1
        return x


class BuggyRingBuffer(RingBuffer):
    """A realistic bug: push forgets the head, so after a pop it overwrites a live item."""

    def push(self, x):
        if self.count == len(self.buf):
            raise OverflowError("full")
        self.buf[self.count % len(self.buf)] = x
        self.count += 1
