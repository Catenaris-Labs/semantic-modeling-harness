// The code under test: two previews written in JavaScript.
'use strict'

// Counts code points, as the semantic model says.
function preview(text, limit) {
  const chars = Array.from(text)
  return chars.length <= limit ? text : chars.slice(0, limit).join('') + '…'
}

// A realistic bug: String.length and slice count UTF-16 units, so an emoji
// counts as two and can be cut in half.
function previewUtf16(text, limit) {
  return text.length <= limit ? text : text.slice(0, limit) + '…'
}

module.exports = { preview, previewUtf16 }
