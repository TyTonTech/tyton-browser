//! The connection of TyTon's VPN tabs: a way into the Tor network for one running browser.
//!
//!   tyton-vpn.exe <folder>      keeps what it knows about the network in that folder
//!
//! The browser starts it when a tab first needs it, and writes one line to it: a secret. It
//! answers with lines of its own:
//!
//!   port 50123      it takes connections there, on this computer only (SOCKS 5, see socks.rs)
//!   progress 45     how far it is with finding its way into the network, in percent
//!   ready           websites can be reached
//!   failed <why>    it gives up, and ends
//!
//! Only who knows the secret gets through, so that no other program can use it. It ends as soon
//! as the browser closes its side, however that came about.

#![cfg_attr(windows, windows_subsystem = "windows")]

mod socks;

use std::collections::HashMap;
use std::process::ExitCode;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use arti_client::config::TorClientConfigBuilder;
use arti_client::{BootstrapBehavior, IsolationToken, StreamPrefs, TorClient};
use futures::StreamExt;
use tokio::io::{copy_bidirectional, AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tor_rtcompat::PreferredRuntime;

/// How long a program may take to say where it wants to go.
const LONGEST_GREETING: Duration = Duration::from_secs(10);

type Tor = Arc<TorClient<PreferredRuntime>>;

#[tokio::main]
async fn main() -> ExitCode {
    let Some(folder) = std::env::args_os().nth(1) else {
        return ExitCode::from(2);
    };
    let mut browser = BufReader::new(tokio::io::stdin());
    let mut secret = String::new();
    if !matches!(browser.read_line(&mut secret).await, Ok(1..)) || secret.trim().is_empty() {
        return ExitCode::from(2);
    }
    let gone = async {
        let mut rest = [0; 64];
        while matches!(browser.read(&mut rest).await, Ok(1..)) {}
    };
    tokio::select! {
        // Reading goes on in a thread of its own that can't be stopped, so this doesn't wait for it.
        () = gone => std::process::exit(0),
        Err(why) = run(folder.into(), secret.trim().into()) => {
            say(&format!("failed {}", why.to_string().replace('\n', " "))).await;
            std::process::exit(1)
        }
    }
}

async fn say(line: &str) {
    let mut out = tokio::io::stdout();
    // If the browser is gone, reading from it says so too.
    let _ = out.write_all(format!("{line}\n").as_bytes()).await;
    let _ = out.flush().await;
}

type Failure = Box<dyn std::error::Error + Send + Sync>;

/// Works until something goes wrong for good.
async fn run(folder: std::path::PathBuf, secret: Arc<str>) -> Result<std::convert::Infallible, Failure> {
    let config = TorClientConfigBuilder::from_directories(folder.join("state"), folder.join("cache")).build()?;
    let tor: Tor = TorClient::builder()
        .config(config)
        .bootstrap_behavior(BootstrapBehavior::Manual)
        .create_unbootstrapped()?
        .into();
    let listener = TcpListener::bind(("127.0.0.1", 0)).await?;
    say(&format!("port {}", listener.local_addr()?.port())).await;

    let mut events = tor.bootstrap_events();
    tokio::spawn(async move {
        let mut last = 0;
        while let Some(status) = events.next().await {
            let percent = (status.as_frac() * 100.0) as u32;
            if percent > last && percent < 100 {
                last = percent;
                say(&format!("progress {percent}")).await;
            }
        }
    });
    tor.bootstrap().await?;
    say("ready").await;

    let circuits = Arc::new(Circuits::default());
    loop {
        // An error here is about one connection that broke off, not about the next ones.
        let Ok((stream, _)) = listener.accept().await else {
            tokio::time::sleep(Duration::from_millis(50)).await;
            continue;
        };
        let (tor, secret, circuits) = (tor.clone(), secret.clone(), circuits.clone());
        tokio::spawn(async move {
            let _ = serve(stream, tor, &secret, &circuits).await;
        });
    }
}

/// Websites get different ways through the network, so that they can't tell by the address that
/// they have the same visitor.
#[derive(Default)]
struct Circuits(Mutex<HashMap<String, IsolationToken>>);

impl Circuits {
    fn of(&self, website: &str) -> IsolationToken {
        let mut known = self.0.lock().unwrap();
        *known.entry(website.into()).or_insert_with(IsolationToken::new)
    }
}

async fn serve(mut stream: TcpStream, tor: Tor, secret: &str, circuits: &Circuits) -> std::io::Result<()> {
    stream.set_nodelay(true)?;
    let greeting = tokio::time::timeout(LONGEST_GREETING, socks::greet(&mut stream, secret));
    let request = greeting.await??;
    let mut prefs = StreamPrefs::new();
    prefs.set_isolation(circuits.of(&request.website));
    match tor.connect_with_prefs((request.host.as_str(), request.port), &prefs).await {
        Ok(mut far) => {
            socks::answer(&mut stream, socks::OPEN).await?;
            copy_bidirectional(&mut stream, &mut far).await?;
        }
        Err(_) => socks::answer(&mut stream, socks::UNREACHABLE).await?,
    }
    Ok(())
}
