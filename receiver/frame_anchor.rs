// Record fingerprints only. IO never blocks the media pipeline.
use std::io::Write;
use std::sync::{OnceLock, mpsc::{sync_channel, SyncSender}};
use std::time::{SystemTime, UNIX_EPOCH};

fn fingerprint(data: &[u8]) -> Option<u64> {
    let mut pos = 0;
    while let Some(i) = data[pos..].windows(3).position(|w| w == [0, 0, 1]) {
        let start = pos + i + 3;
        let end = data[start..].windows(3).position(|w| w == [0, 0, 1])
            .map_or(data.len(), |j| start+j);
        let mut stop = end;
        while stop > start && data[stop-1] == 0 { stop -= 1; }
        let nal = &data[start..stop];
        if nal.len() >= 128 && nal[0] & 31 == 5 {
            let mut h = 14695981039346656037u64;
            for b in (nal.len() as u64).to_le_bytes().iter().chain(nal[..64].iter()).chain(nal[nal.len()-64..].iter()) {
                h = (h ^ u64::from(*b)).wrapping_mul(1099511628211);
            }
            return Some(h);
        }
        pos = end;
    }
    None
}

pub(super) fn observe(data: &[u8], utc: Option<u32>) {
    static TX: OnceLock<SyncSender<(u64,u32)>> = OnceLock::new();
    let Some(utc) = utc else {return};
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs();
    if now.abs_diff(u64::from(utc)) > 180 {return}
    let Some(hash) = fingerprint(data) else {return};
    let tx = TX.get_or_init(|| {
        let (tx, rx) = sync_channel::<(u64,u32)>(16);
        std::thread::spawn(move || {
            let Ok(id) = std::env::var("VORTEX_CAMERA_ID") else {return};
            if id.len() != 32 || !id.bytes().all(|c| c.is_ascii_hexdigit()) {return}
            let dir = std::path::Path::new("/run/vortex-reolink/frame-clock").join(id);
            for (key, sec) in rx {
                if std::fs::create_dir_all(&dir).is_err() {continue}
                let tmp = dir.join(format!(".{}.tmp",std::process::id()));
                if std::fs::File::create(&tmp).and_then(|mut f| writeln!(f,"{key:016x} {sec}")).is_ok() {
                    let _ = std::fs::rename(tmp,dir.join(format!("{:03x}",key % 1024)));
                }
            }
        });
        tx
    });
    let _ = tx.try_send((hash,utc));
}

#[cfg(test)]
mod tests {
    #[test]
    fn fingerprint_matches_consumer() {
        let mut data = vec![0,0,1,0x65];
        data.extend(1u8..=160);
        assert_eq!(super::fingerprint(&data),Some(8204720235587156961u64));
    }
}
