use std::collections::BTreeMap;
use std::path::PathBuf;
use std::process::ExitCode;

use god_governance::admission::{self, LiveProbes};

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1).collect::<Vec<_>>();
    let mut pins: Option<PathBuf> = None;
    if args.first().map(String::as_str) == Some("--pins") {
        if args.len() < 2 {
            eprintln!("usage: god-governance [--pins FILE] --status");
            return ExitCode::from(2);
        }
        pins = Some(PathBuf::from(&args[1]));
        args.drain(0..2);
    }
    if args.len() != 1 || args[0] != "--status" {
        eprintln!(
            "usage: god-governance [--pins FILE] --status\ncheck-only reference; it never launches anything"
        );
        return ExitCode::from(2);
    }

    let home = match std::env::var_os("HOME") {
        Some(home) => PathBuf::from(home),
        None => {
            eprintln!("CONFIG: HOME is not set");
            return ExitCode::from(2);
        }
    };
    let environ: BTreeMap<String, String> = std::env::vars().collect();
    match admission::main_status(pins.as_deref(), &home, &LiveProbes, &environ) {
        Ok(message) => {
            let mut lines = message.lines();
            if let Some(event) = lines.next() {
                eprintln!("{event}");
            }
            if let Some(pass) = lines.next() {
                println!("{pass}");
            }
            ExitCode::SUCCESS
        }
        Err(message) => {
            eprintln!("{message}");
            if message.starts_with("CONFIG:") {
                ExitCode::from(2)
            } else {
                ExitCode::from(1)
            }
        }
    }
}
