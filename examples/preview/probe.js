// Probe: reads cases on stdin, calls the JavaScript preview, writes the result.
'use strict'
const readline = require('node:readline')
const { preview, previewUtf16 } = require('./preview.js')

const target = process.argv.includes('--utf16') ? previewUtf16 : preview
const rl = readline.createInterface({ input: process.stdin })
rl.on('line', (line) => {
  if (!line.trim()) return
  const { id, input } = JSON.parse(line)
  process.stdout.write(JSON.stringify({ id, output: { preview: target(input.text, input.limit) } }) + '\n')
})
