use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{mpsc, Arc};
use std::thread;
use std::time::{Duration, Instant};

use crate::oui;

const SWEEP_PAYLOAD: &[u8] = b"nettool_sweep_probe_123456789012";

#[derive(Debug, Clone)]
pub struct SweepHostEvent {
    pub ip: String,
    pub online: bool,
    pub mode: Option<&'static str>,
    pub time_ms: Option<f64>,
    pub ttl: Option<u8>,
    pub mac: String,
    pub vendor: String,
}

#[derive(Debug, Clone)]
pub struct TcpPortEvent {
    pub port: u16,
    pub state: &'static str,
    pub ms: f64,
}

#[cfg(windows)]
pub fn probe_icmp_win32(ip: &str, timeout_ms: u32) -> (bool, Option<f64>, Option<u8>) {
    use windows_sys::Win32::Foundation::INVALID_HANDLE_VALUE;
    use windows_sys::Win32::NetworkManagement::IpHelper::{
        IcmpCloseHandle, IcmpCreateFile, IcmpSendEcho, ICMP_ECHO_REPLY, ICMP_ECHO_REPLY32,
        IP_SUCCESS,
    };

    let Ok(addr) = ip.trim().parse::<Ipv4Addr>() else {
        return (false, None, None);
    };
    let dest = u32::from_ne_bytes(addr.octets());
    let timeout = timeout_ms.max(50);

    unsafe {
        let handle = IcmpCreateFile();
        if handle.is_null() || handle == INVALID_HANDLE_VALUE {
            return (false, None, None);
        }

        let reply_size = std::mem::size_of::<ICMP_ECHO_REPLY>() + SWEEP_PAYLOAD.len() + 64;
        let words = (reply_size + 7) / 8;
        let mut buf = vec![0u64; words];
        let count = IcmpSendEcho(
            handle,
            dest,
            SWEEP_PAYLOAD.as_ptr() as *const _,
            SWEEP_PAYLOAD.len() as u16,
            std::ptr::null(),
            buf.as_mut_ptr() as *mut _,
            (words * 8) as u32,
            timeout,
        );
        IcmpCloseHandle(handle);

        if count > 0 {
            let reply = &*(buf.as_ptr() as *const ICMP_ECHO_REPLY32);
            if reply.Status == IP_SUCCESS {
                return (true, Some(reply.RoundTripTime as f64), Some(reply.Options.Ttl));
            }
        }
        (false, None, None)
    }
}

#[cfg(not(windows))]
pub fn probe_icmp_win32(_ip: &str, _timeout_ms: u32) -> (bool, Option<f64>, Option<u8>) {
    (false, None, None)
}

#[cfg(windows)]
pub fn probe_arp_win32(ip: &str) -> String {
    use windows_sys::Win32::Foundation::NO_ERROR;
    use windows_sys::Win32::NetworkManagement::IpHelper::SendARP;

    let Ok(addr) = ip.trim().parse::<Ipv4Addr>() else {
        return String::new();
    };
    let dest = u32::from_ne_bytes(addr.octets());
    let mut mac_buf = [0u8; 8];
    let mut mac_len: u32 = 6;

    let rc = unsafe { SendARP(dest, 0, mac_buf.as_mut_ptr() as *mut _, &mut mac_len) };
    if rc != NO_ERROR || mac_len != 6 {
        return String::new();
    }
    let raw = &mac_buf[..6];
    if raw == [0u8; 6] || raw == [0xFFu8; 6] {
        return String::new();
    }
    format!(
        "{:02X}-{:02X}-{:02X}-{:02X}-{:02X}-{:02X}",
        raw[0], raw[1], raw[2], raw[3], raw[4], raw[5]
    )
}

#[cfg(not(windows))]
pub fn probe_arp_win32(_ip: &str) -> String {
    String::new()
}

pub fn probe_lan_host(ip: &str, timeout_ms: u32) -> SweepHostEvent {
    let (icmp_ok, rtt, ttl) = probe_icmp_win32(ip, timeout_ms);
    let mac = probe_arp_win32(ip);
    let mac_fmt = if mac.is_empty() {
        String::new()
    } else {
        oui::format_mac(&mac)
    };
    let vendor = if mac_fmt.is_empty() {
        String::new()
    } else {
        oui::lookup_vendor(&mac_fmt, None)
    };

    if icmp_ok {
        SweepHostEvent {
            ip: ip.to_string(),
            online: true,
            mode: Some("icmp"),
            time_ms: Some(rtt.unwrap_or(0.0)),
            ttl,
            mac: mac_fmt,
            vendor,
        }
    } else if !mac_fmt.is_empty() {
        SweepHostEvent {
            ip: ip.to_string(),
            online: true,
            mode: Some("arp_only"),
            time_ms: None,
            ttl: None,
            mac: mac_fmt,
            vendor,
        }
    } else {
        SweepHostEvent {
            ip: ip.to_string(),
            online: false,
            mode: None,
            time_ms: None,
            ttl: None,
            mac: String::new(),
            vendor: String::new(),
        }
    }
}

/// 啟動無 GIL 原生執行緒池執行高並發 ICMP + ARP 混合掃描。
/// 回傳 (事件接收端, 取消旗標)，讓呼叫端可邊收事件邊檢查取消。
pub fn spawn_ping_sweep(
    ips: Vec<String>,
    timeout_ms: u32,
    concurrency: usize,
) -> (mpsc::Receiver<SweepHostEvent>, Arc<AtomicBool>) {
    let total = ips.len();
    let workers = concurrency.clamp(1, total.max(1).min(128));
    let timeout = timeout_ms.max(50);

    let ips_arc = Arc::new(ips);
    let next_idx = Arc::new(AtomicUsize::new(0));
    let stop = Arc::new(AtomicBool::new(false));
    let (tx, rx) = mpsc::channel();

    for _ in 0..workers {
        let ips_ref = Arc::clone(&ips_arc);
        let idx_ref = Arc::clone(&next_idx);
        let stop_ref = Arc::clone(&stop);
        let tx_worker = tx.clone();

        thread::spawn(move || loop {
            if stop_ref.load(Ordering::Relaxed) {
                break;
            }
            let idx = idx_ref.fetch_add(1, Ordering::Relaxed);
            if idx >= ips_ref.len() {
                break;
            }
            let ev = probe_lan_host(&ips_ref[idx], timeout);
            if stop_ref.load(Ordering::Relaxed) || tx_worker.send(ev).is_err() {
                break;
            }
        });
    }
    drop(tx);
    (rx, stop)
}

/// 單埠 TCP connect 探測（同時支援 IPv4 / IPv6），回傳 ("open"|"closed"|"filtered", 耗時 ms)。
pub fn probe_tcp(ip: &str, port: u16, timeout_ms: u32) -> (&'static str, f64) {
    let Ok(addr) = ip.trim().parse::<IpAddr>() else {
        return ("filtered", 0.0);
    };
    let sock = SocketAddr::new(addr, port);
    let timeout = Duration::from_millis(timeout_ms.max(50) as u64);
    let t0 = Instant::now();

    let state = match TcpStream::connect_timeout(&sock, timeout) {
        Ok(stream) => {
            drop(stream);
            "open"
        }
        Err(err) => {
            if err.kind() == std::io::ErrorKind::ConnectionRefused
                || err.raw_os_error() == Some(10061)
            {
                "closed"
            } else {
                "filtered"
            }
        }
    };
    let ms = (t0.elapsed().as_secs_f64() * 1000.0 * 10.0).round() / 10.0;
    (state, ms)
}

/// 啟動無 GIL 原生執行緒池執行高並發 TCP Port 掃描。
pub fn spawn_tcp_scan(
    ip: String,
    ports: Vec<u16>,
    timeout_ms: u32,
    concurrency: usize,
) -> (mpsc::Receiver<TcpPortEvent>, Arc<AtomicBool>) {
    let total = ports.len();
    let workers = concurrency.clamp(1, total.max(1).min(512));
    let timeout = timeout_ms.max(50);

    let ip_arc = Arc::new(ip);
    let ports_arc = Arc::new(ports);
    let next_idx = Arc::new(AtomicUsize::new(0));
    let stop = Arc::new(AtomicBool::new(false));
    let (tx, rx) = mpsc::channel();

    for _ in 0..workers {
        let ip_ref = Arc::clone(&ip_arc);
        let ports_ref = Arc::clone(&ports_arc);
        let idx_ref = Arc::clone(&next_idx);
        let stop_ref = Arc::clone(&stop);
        let tx_worker = tx.clone();

        thread::spawn(move || loop {
            if stop_ref.load(Ordering::Relaxed) {
                break;
            }
            let idx = idx_ref.fetch_add(1, Ordering::Relaxed);
            if idx >= ports_ref.len() {
                break;
            }
            let port = ports_ref[idx];
            let (state, ms) = probe_tcp(&ip_ref, port, timeout);
            let ev = TcpPortEvent { port, state, ms };
            if stop_ref.load(Ordering::Relaxed) || tx_worker.send(ev).is_err() {
                break;
            }
        });
    }
    drop(tx);
    (rx, stop)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn test_probe_tcp_open_and_closed() {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind loopback");
        let open_port = listener.local_addr().unwrap().port();

        let closed_listener = TcpListener::bind("127.0.0.1:0").expect("bind temp");
        let closed_port = closed_listener.local_addr().unwrap().port();
        drop(closed_listener);

        let (rx, _stop) = spawn_tcp_scan(
            "127.0.0.1".to_string(),
            vec![open_port, closed_port],
            300,
            4,
        );
        let results: Vec<_> = rx.into_iter().collect();
        assert_eq!(results.len(), 2);
        let open_ev = results.iter().find(|r| r.port == open_port).unwrap();
        assert_eq!(open_ev.state, "open");
        let closed_ev = results.iter().find(|r| r.port == closed_port).unwrap();
        assert!(
            matches!(closed_ev.state, "closed" | "filtered"),
            "unexpected state for closed port: {}",
            closed_ev.state
        );
    }

    #[cfg(windows)]
    #[test]
    fn test_spawn_ping_sweep_loopback_and_cancel() {
        let (rx, stop) = spawn_ping_sweep(vec!["127.0.0.1".to_string()], 500, 4);
        let evs: Vec<_> = rx.into_iter().collect();
        assert_eq!(evs.len(), 1);
        assert!(evs[0].online);
        assert_eq!(evs[0].mode, Some("icmp"));
        assert_eq!(evs[0].ttl, Some(128));
        stop.store(true, Ordering::Relaxed);
    }

    #[cfg(windows)]
    #[test]
    fn test_probe_icmp_loopback() {
        let (ok, rtt, ttl) = probe_icmp_win32("127.0.0.1", 500);
        assert!(ok, "loopback ICMP should succeed");
        assert!(rtt.is_some());
        assert_eq!(ttl, Some(128), "ICMP_ECHO_REPLY32 TTL on Windows loopback should be 128");
    }
}
