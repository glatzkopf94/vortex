//! UID-only motion subscriber. Configuration arrives on private stdin.
use neolink_core::bc_protocol::{BcCamera, BcCameraOpt, ConnectionProtocol, Credentials, DiscoveryMethods, MotionStatus};
use std::io::{self, BufRead};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tokio::time::{interval, timeout, MissedTickBehavior};

async fn session() -> Result<(), &'static str> {
    let opts = {
        let input = io::stdin();
        let mut lines = input.lock().lines();
        let mut field = || lines.next().and_then(Result::ok).ok_or("CONFIG");
        BcCameraOpt {
            name: "vortex-motion".into(), channel_id: 0, addrs: vec![], port: None,
            uid: Some(field()?), protocol: ConnectionProtocol::TcpUdp,
            discovery: DiscoveryMethods::Relay, max_discovery_retries: 3,
            credentials: Credentials { username: field()?, password: Some(field()?) },
            debug: false,
        }
    };
    let cam = timeout(Duration::from_secs(90), BcCamera::new(&opts))
        .await.map_err(|_| "CONNECT")?.map_err(|_| "CONNECT")?;
    println!("LOGIN");
    timeout(Duration::from_secs(18), cam.login()).await.map_err(|_| "LOGIN_TIMEOUT")?.map_err(|_| "LOGIN_FAILED")?;
    let mut motion = timeout(Duration::from_secs(18), cam.listen_on_motion())
        .await.map_err(|_| "SUBSCRIBE")?.map_err(|_| "SUBSCRIBE")?;
    println!("READY");
    let mut check = interval(Duration::from_secs(15));
    check.set_missed_tick_behavior(MissedTickBehavior::Delay);
    check.tick().await;
    let mut drain = interval(Duration::from_millis(150));
    drain.set_missed_tick_behavior(MissedTickBehavior::Delay);
    loop {
        tokio::select! {
            result = cam.join() => {let _ = result; return Err("LOST");},
            _ = check.tick() => {
                timeout(Duration::from_secs(8), cam.ping()).await.map_err(|_| "LOST")?.map_err(|_| "LOST")?;
            },
            _ = drain.tick() => {
                for event in motion.consume_motion_events().map_err(|_| "LOST")? {
                    let (state, at) = match event {
                        MotionStatus::Start(t) => ("START", t),
                        MotionStatus::Stop(t) => ("STOP", t),
                        MotionStatus::NoChange(_) => continue,
                    };
                    let epoch = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|_| "CLOCK")?;
                    println!("{} {:.3}", state, epoch.saturating_sub(at.elapsed()).as_secs_f64());
                }
            }
        }
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    if std::env::args().nth(1).as_deref() == Some("--version") {
        println!("vortex-uid-motion 1.9");
        return;
    }
    if let Err(code) = session().await {
        println!("ERROR {}", code);
        std::process::exit(1);
    }
}
