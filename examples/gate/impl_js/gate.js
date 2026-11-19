// The gate written in JavaScript.
'use strict'

function resolve(decision, approval, hasAgent) {
  if (decision !== 'ask') return decision
  if (approval === null || !hasAgent) return 'deny'
  return approval === 'granted' ? 'allow' : 'deny'
}

function runs({ decision, approval, hasAgent, guards }) {
  if (resolve(decision, approval, hasAgent) !== 'allow') return false
  return !guards.some(Boolean)
}

// Same gate with a realistic bug: an approved call skips the guards.
function runsBuggy({ decision, approval, hasAgent, guards }) {
  if (decision === 'ask' && approval === 'granted' && hasAgent) return true
  return runs({ decision, approval, hasAgent, guards })
}

module.exports = { runs, runsBuggy }
