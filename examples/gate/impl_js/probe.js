// Probe: reads cases on stdin, calls the JavaScript gate, writes observations.
'use strict'
const readline = require('node:readline')
const { runs, runsBuggy } = require('./gate.js')

const target = process.argv.includes('--buggy') ? runsBuggy : runs
const rl = readline.createInterface({ input: process.stdin })
rl.on('line', (line) => {
  if (!line.trim()) return
  const { id, input } = JSON.parse(line)
  process.stdout.write(JSON.stringify({ id, output: { runs: target(input) } }) + '\n')
})
