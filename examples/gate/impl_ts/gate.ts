// The gate written in TypeScript (run by Node directly: it strips the types).

export type Decision = 'allow' | 'deny' | 'ask'
export type Approval = 'granted' | 'rejected' | null

export interface Call {
  decision: Decision
  approval: Approval
  hasAgent: boolean
  guards: boolean[]
}

function resolve(decision: Decision, approval: Approval, hasAgent: boolean): Decision {
  if (decision !== 'ask') return decision
  if (approval === null || !hasAgent) return 'deny'
  return approval === 'granted' ? 'allow' : 'deny'
}

export function runs(call: Call): boolean {
  if (resolve(call.decision, call.approval, call.hasAgent) !== 'allow') return false
  return !call.guards.some(Boolean)
}
