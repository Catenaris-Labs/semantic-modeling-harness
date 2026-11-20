// The code under test: two variances written in JavaScript.
'use strict'

// Two passes: the mean first, then the squared deviations from it.
function variance (xs) {
  if (xs.length === 0) throw new Error('empty')
  const mean = xs.reduce((a, b) => a + b, 0) / xs.length
  return xs.reduce((a, x) => a + (x - mean) * (x - mean), 0) / xs.length
}

// A realistic bug: the one-pass textbook formula E[x^2] - E[x]^2, which
// cancels catastrophically when the values are large compared to their spread.
function varianceOnePass (xs) {
  if (xs.length === 0) throw new Error('empty')
  let sum = 0
  let sumSq = 0
  for (const x of xs) { sum += x; sumSq += x * x }
  const mean = sum / xs.length
  return sumSq / xs.length - mean * mean
}

module.exports = { variance, varianceOnePass }
