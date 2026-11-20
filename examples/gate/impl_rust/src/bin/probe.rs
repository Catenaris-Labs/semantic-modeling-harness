//! Probe: reads cases on stdin, calls the Rust gate, writes observations.
//! It only translates JSON to a call and back.

use gate::{runs, Approval, Decision};
use serde::Deserialize;
use std::io::{self, BufRead, Write};

#[derive(Deserialize)]
struct Case {
    id: i64,
    input: Input,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Input {
    decision: String,
    approval: Option<String>,
    has_agent: bool,
    guards: Vec<bool>,
}

fn decision(s: &str) -> Decision {
    match s {
        "allow" => Decision::Allow,
        "deny" => Decision::Deny,
        _ => Decision::Ask,
    }
}

fn approval(s: &Option<String>) -> Option<Approval> {
    match s.as_deref() {
        Some("granted") => Some(Approval::Granted),
        Some(_) => Some(Approval::Rejected),
        None => None,
    }
}

fn main() {
    let stdout = io::stdout();
    let mut out = stdout.lock();
    for line in io::stdin().lock().lines() {
        let line = line.expect("stdin is UTF-8");
        if line.trim().is_empty() {
            continue;
        }
        let case: Case = serde_json::from_str(&line).expect("a case smh sent");
        let i = &case.input;
        let result = runs(decision(&i.decision), approval(&i.approval), i.has_agent, &i.guards);
        writeln!(out, "{}", serde_json::json!({"id": case.id, "output": {"runs": result}})).unwrap();
    }
}
