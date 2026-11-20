// Probe: reads cases on stdin, calls the JavaScript tree summary, writes the result.
'use strict'
const readline = require('node:readline')
const { summary } = require('./tree.js')

const options = { preorderBug: process.argv.includes('--preorder') }
const rl = readline.createInterface({ input: process.stdin })
rl.on('line', (line) => {
  if (!line.trim()) return
  const { id, input } = JSON.parse(line)
  process.stdout.write(JSON.stringify({ id, output: summary(input.tree, options) }) + '\n')
})
