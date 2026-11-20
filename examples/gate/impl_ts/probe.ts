// Probe: reads cases on stdin, calls the TypeScript gate, writes observations.
import { runs, type Call } from './gate.ts'

let buffer = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', (chunk: string) => { buffer += chunk })
process.stdin.on('end', () => {
  for (const line of buffer.split('\n')) {
    if (!line.trim()) continue
    const { id, input } = JSON.parse(line) as { id: number, input: Call }
    process.stdout.write(JSON.stringify({ id, output: { runs: runs(input) } }) + '\n')
  }
})
