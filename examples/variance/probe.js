// Probe: reads cases on stdin, calls the JavaScript variance, writes the result.
'use strict'
const readline = require('node:readline')
const { variance, varianceOnePass } = require('./variance.js')

const target = process.argv.includes('--one-pass') ? varianceOnePass : variance
const rl = readline.createInterface({ input: process.stdin })
rl.on('line', (line) => {
  if (!line.trim()) return
  const { id, input } = JSON.parse(line)
  try {
    process.stdout.write(JSON.stringify({ id, output: { variance: target(input.xs.map(Number)) } }) + '\n')
  } catch (e) {
    process.stdout.write(JSON.stringify({ id, error: String(e) }) + '\n')
  }
})
