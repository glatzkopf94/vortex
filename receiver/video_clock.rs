// Camera microseconds are relative and wrap after about 71.6 minutes.
// Each RTSP session has its own zero point, just as the audio track does.
#[derive(Default)]
pub(super) struct VideoClock {
    anchor: Option<(u32, u64)>,
    last_pts: u64,
    last_arrival: u64,
}

impl VideoClock {
    pub(super) fn timestamp(&mut self, raw: u32, arrival_us: u64, fps: u32) -> u64 {
        let (previous_raw, anchor_pts) = match self.anchor {
            Some(anchor) => anchor,
            None => {
                self.anchor = Some((raw, 0));
                self.last_arrival = arrival_us;
                return 0;
            }
        };
        let elapsed = arrival_us.saturating_sub(self.last_arrival);
        let delta = u64::from(raw.wrapping_sub(previous_raw));
        // Preserve missing frames and true pauses. A small backwards step is
        // a reordered timestamp, a large backwards step usually a clock reset.
        let plausible = delta <= 30_000_000_u64.max(elapsed.saturating_add(2_000_000));
        let nominal = 1_000_000 / u64::from(fps.clamp(1, 120));
        let pts = if delta != 0 && plausible {
            let time = (anchor_pts + delta).max(self.last_pts + 1);
            // Preserve the original mapping when monotonicity clamped a frame.
            self.anchor = Some((raw, anchor_pts + delta));
            time
        } else {
            // No camera progress: fall back to elapsed receiver time. Locally
            // prebuffered frames may be delivered together at session start.
            let step = if elapsed >= 1_000 { elapsed } else { nominal };
            let time = self.last_pts + step;
            if delta != 0 && previous_raw.wrapping_sub(raw) > 250_000 {
                self.anchor = Some((raw, time));
            }
            time
        };
        self.last_pts = pts;
        self.last_arrival = arrival_us;
        pts
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ten_fps_camera_advertising_fifteen() {
        let mut clock = VideoClock::default();
        for n in 0..=18_000_u32 {
            let camera = 4_200_000_000u32.wrapping_add(n * 100_000);
            assert_eq!(clock.timestamp(camera,u64::from(n)*100_000,15),u64::from(n)*100_000);
        }
    }
    #[test]
    fn gaps_and_bursty_delivery() {
        let mut clock = VideoClock::default();
        assert_eq!(clock.timestamp(1_000,0,15),0);
        assert_eq!(clock.timestamp(101_000,100,15),100_000);
        assert_eq!(clock.timestamp(601_000,800_000,15),600_000);
    }
    #[test]
    fn reset_repeats_and_reordering_stay_monotonic() {
        let mut clock = VideoClock::default();
        let stamps = [2_000_000,2_100_000,5,5,100_005,99_005,200_005];
        let pts: Vec<_> = stamps.iter().enumerate().map(|(i,&r)| clock.timestamp(r,i as u64*100_000,10)).collect();
        assert!(pts.windows(2).all(|p| p[1]>p[0] && p[1]-p[0]<=200_000));
        assert_eq!(pts[2],200_000);
    }
}

/// Audio packets carry a duration but no camera timestamp. Only bridge a
/// missing interval when the lead persists across advancing video frames.
#[derive(Default)]
pub(super) struct AudioClock {
    next: u64,
    behind_since: Option<u64>,
}

impl AudioClock {
    pub(super) fn packet(&mut self, duration: u32, video: &VideoClock) -> (u64, bool) {
        let reference = video.last_pts;
        let mut discontinuity = false;
        if reference.saturating_sub(self.next) > 1_000_000 {
            let since = *self.behind_since.get_or_insert(reference);
            if reference.saturating_sub(since) >= 1_000_000 {
                self.next = reference;
                self.behind_since = None;
                discontinuity = true;
            }
        } else {
            self.behind_since = None;
        }
        let start = self.next;
        self.next += u64::from(duration);
        (start, discontinuity)
    }
}

#[cfg(test)]
mod audio_tests {
    use super::*;
    #[test]
    fn short_burst_and_sustained_loss() {
        let mut audio = AudioClock::default();
        let mut video = VideoClock::default();
        video.last_pts = 1_100_000;
        for i in 0..60 {
            assert_eq!(audio.packet(20_000, &video), (i * 20_000, false));
        }
        video.last_pts = 32_000_000;
        assert_eq!(audio.packet(20_000, &video), (1_200_000, false));
        video.last_pts += 1_000_000;
        assert_eq!(audio.packet(20_000, &video), (33_000_000, true));
        assert_eq!(audio.packet(20_000, &video), (33_020_000, false));
    }
}
