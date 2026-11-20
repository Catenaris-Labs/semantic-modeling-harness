// The code under test: a tree summary without recursion, in JavaScript.
'use strict'

const isNode = (t) => t !== 'leaf'

function summary (tree, { preorderBug = false } = {}) {
  let size = 0
  let height = 0
  const inorder = []
  // Explicit stack of [tree, depth, visited-left?] instead of recursion.
  const stack = [[tree, 0, false]]
  while (stack.length > 0) {
    const [t, depth, leftDone] = stack.pop()
    if (!isNode(t)) { height = Math.max(height, depth); continue }
    const { value, left, right } = t.node
    if (!leftDone) {
      size += 1
      // A realistic bug: recording the value on the first visit (pre-order).
      if (preorderBug) inorder.push(value)
      stack.push([t, depth, true])
      stack.push([left, depth + 1, false])
    } else {
      if (!preorderBug) inorder.push(value)
      stack.push([right, depth + 1, false])
    }
  }
  return { size, height, inorder }
}

module.exports = { summary }
