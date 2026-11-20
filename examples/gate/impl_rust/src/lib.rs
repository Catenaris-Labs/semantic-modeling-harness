//! The gate written in Rust.

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Decision {
    Allow,
    Deny,
    Ask,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Approval {
    Granted,
    Rejected,
}

fn resolve(decision: Decision, approval: Option<Approval>, has_agent: bool) -> Decision {
    if decision != Decision::Ask {
        return decision;
    }
    match approval {
        Some(Approval::Granted) if has_agent => Decision::Allow,
        _ => Decision::Deny,
    }
}

pub fn runs(decision: Decision, approval: Option<Approval>, has_agent: bool, guards: &[bool]) -> bool {
    if resolve(decision, approval, has_agent) != Decision::Allow {
        return false;
    }
    !guards.iter().any(|&denies| denies)
}
