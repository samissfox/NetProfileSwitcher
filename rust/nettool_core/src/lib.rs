mod net;
mod oui;
mod tools;

use std::collections::HashMap;
use std::sync::atomic::Ordering;
use std::sync::mpsc::RecvTimeoutError;
use std::time::Duration;

use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

/// 回傳 Rust 核心模組版本號（供煙霧測試與診斷使用）。
#[pyfunction]
fn core_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

// ---------------------------------------------------------------------------
// Offline OUI functions
// ---------------------------------------------------------------------------
#[pyfunction]
fn normalize_mac(mac: &str) -> String {
    oui::normalize_mac(mac)
}

#[pyfunction]
fn format_mac(mac: &str) -> String {
    oui::format_mac(mac)
}

#[pyfunction]
fn is_random_mac(mac: &str) -> bool {
    oui::is_random_mac(mac)
}

#[pyfunction]
fn builtin_oui_count() -> usize {
    oui::builtin_oui_count()
}

#[pyfunction]
fn builtin_oui_dict() -> HashMap<String, String> {
    oui::builtin_oui_dict()
}

#[pyfunction]
fn load_custom_oui_file(path: &str) -> HashMap<String, String> {
    oui::load_custom_oui_file(path)
}

#[pyfunction]
fn set_custom_oui_map(entries: HashMap<String, String>) -> usize {
    oui::set_custom_oui_map(&entries)
}

#[pyfunction]
#[pyo3(signature = (mac, custom_db=None))]
fn lookup_vendor(mac: &str, custom_db: Option<HashMap<String, String>>) -> String {
    oui::lookup_vendor(mac, custom_db.as_ref())
}

// ---------------------------------------------------------------------------
// High-concurrency network diagnostic tools (ICMP + ARP sweep, TCP port scan)
// ---------------------------------------------------------------------------
#[pyfunction]
#[pyo3(signature = (ip, timeout_ms=200))]
fn probe_icmp(py: Python<'_>, ip: &str, timeout_ms: u32) -> (bool, Option<f64>, Option<u8>) {
    let ip_owned = ip.to_string();
    py.allow_threads(move || tools::probe_icmp_win32(&ip_owned, timeout_ms))
}

#[pyfunction]
fn probe_arp(py: Python<'_>, ip: &str) -> String {
    let ip_owned = ip.to_string();
    py.allow_threads(move || tools::probe_arp_win32(&ip_owned))
}

#[pyfunction]
#[pyo3(signature = (ip, port, timeout_ms=400))]
fn probe_tcp(py: Python<'_>, ip: &str, port: u16, timeout_ms: u32) -> (&'static str, f64) {
    let ip_owned = ip.to_string();
    py.allow_threads(move || tools::probe_tcp(&ip_owned, port, timeout_ms))
}

fn check_cancelled(py: Python<'_>, is_cancelled: &Option<Py<PyAny>>) -> PyResult<bool> {
    match is_cancelled {
        Some(cb) => cb.call0(py)?.is_truthy(py),
        None => Ok(false),
    }
}

fn emit_sweep_event(py: Python<'_>, emit: &Py<PyAny>, ev: tools::SweepHostEvent) -> PyResult<()> {
    let d = PyDict::new(py);
    d.set_item("type", "sweep_host")?;
    d.set_item("ip", ev.ip)?;
    d.set_item("online", ev.online)?;
    if ev.online {
        d.set_item("mode", ev.mode.unwrap_or("icmp"))?;
        d.set_item("time_ms", ev.time_ms)?;
        d.set_item("ttl", ev.ttl)?;
        d.set_item("mac", ev.mac)?;
        d.set_item("vendor", ev.vendor)?;
    }
    emit.call1(py, (d,))?;
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (ips, timeout_ms, concurrency, emit, is_cancelled=None))]
fn ping_sweep(
    py: Python<'_>,
    ips: Vec<String>,
    timeout_ms: u32,
    concurrency: usize,
    emit: Py<PyAny>,
    is_cancelled: Option<Py<PyAny>>,
) -> PyResult<()> {
    if ips.is_empty() {
        return Ok(());
    }
    let (mut rx, stop) = tools::spawn_ping_sweep(ips, timeout_ms, concurrency);
    loop {
        if check_cancelled(py, &is_cancelled)? {
            stop.store(true, Ordering::Relaxed);
            return Ok(());
        }
        let (rx_back, next) = py.allow_threads(move || {
            let res = rx.recv_timeout(Duration::from_millis(30));
            (rx, res)
        });
        rx = rx_back;
        match next {
            Ok(first) => {
                emit_sweep_event(py, &emit, first)?;
                while let Ok(more) = rx.try_recv() {
                    if check_cancelled(py, &is_cancelled)? {
                        stop.store(true, Ordering::Relaxed);
                        return Ok(());
                    }
                    emit_sweep_event(py, &emit, more)?;
                }
            }
            Err(RecvTimeoutError::Timeout) => continue,
            Err(RecvTimeoutError::Disconnected) => break,
        }
    }
    Ok(())
}

fn emit_port_event(py: Python<'_>, emit: &Py<PyAny>, ev: tools::TcpPortEvent) -> PyResult<()> {
    let d = PyDict::new(py);
    d.set_item("type", "port")?;
    d.set_item("port", ev.port)?;
    d.set_item("state", ev.state)?;
    d.set_item("ms", ev.ms)?;
    emit.call1(py, (d,))?;
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (ip, ports, timeout_ms, concurrency, emit, is_cancelled=None))]
fn tcp_scan(
    py: Python<'_>,
    ip: String,
    ports: Vec<u16>,
    timeout_ms: u32,
    concurrency: usize,
    emit: Py<PyAny>,
    is_cancelled: Option<Py<PyAny>>,
) -> PyResult<()> {
    if ports.is_empty() {
        return Ok(());
    }
    let (mut rx, stop) = tools::spawn_tcp_scan(ip, ports, timeout_ms, concurrency);
    loop {
        if check_cancelled(py, &is_cancelled)? {
            stop.store(true, Ordering::Relaxed);
            return Ok(());
        }
        let (rx_back, next) = py.allow_threads(move || {
            let res = rx.recv_timeout(Duration::from_millis(30));
            (rx, res)
        });
        rx = rx_back;
        match next {
            Ok(first) => {
                emit_port_event(py, &emit, first)?;
                while let Ok(more) = rx.try_recv() {
                    if check_cancelled(py, &is_cancelled)? {
                        stop.store(true, Ordering::Relaxed);
                        return Ok(());
                    }
                    emit_port_event(py, &emit, more)?;
                }
            }
            Err(RecvTimeoutError::Timeout) => continue,
            Err(RecvTimeoutError::Disconnected) => break,
        }
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Native Windows network adapter query & netsh IP/DNS apply
// ---------------------------------------------------------------------------
#[pyfunction]
fn query_adapters_win32(py: Python<'_>) -> PyResult<Py<PyList>> {
    let records = py
        .allow_threads(net::query_adapters_win32)
        .map_err(PyRuntimeError::new_err)?;
    let list = PyList::empty(py);
    for rec in records {
        let d = PyDict::new(py);
        d.set_item("name", rec.name)?;
        d.set_item("description", rec.description)?;
        d.set_item("status", rec.status)?;
        d.set_item("mac", rec.mac)?;
        d.set_item("if_index", rec.if_index)?;
        d.set_item("hardware", rec.hardware)?;
        d.set_item("dhcp_enabled", rec.dhcp_enabled)?;
        d.set_item("ip_address", rec.ip_address)?;
        d.set_item("subnet_mask", rec.subnet_mask)?;
        d.set_item("gateway", rec.gateway)?;
        d.set_item("dns_dhcp", rec.dns_dhcp)?;
        d.set_item("dns_servers", rec.dns_servers)?;
        d.set_item("vlan_supported", rec.vlan_supported)?;
        d.set_item("vlan_id", rec.vlan_id)?;
        d.set_item("ipv6_dhcp_enabled", rec.ipv6_dhcp_enabled)?;
        d.set_item("ipv6_address", rec.ipv6_address)?;
        d.set_item("ipv6_link_local", rec.ipv6_link_local)?;
        d.set_item("ipv6_prefix", rec.ipv6_prefix)?;
        d.set_item("ipv6_gateway", rec.ipv6_gateway)?;
        d.set_item("ipv6_dns_dhcp", rec.ipv6_dns_dhcp)?;
        d.set_item("ipv6_dns_servers", rec.ipv6_dns_servers)?;
        list.append(d)?;
    }
    Ok(list.unbind())
}

#[pyfunction]
fn query_ipv6_neighbors_win32(py: Python<'_>) -> PyResult<Py<PyList>> {
    let rows = py
        .allow_threads(net::query_ipv6_neighbors_win32)
        .map_err(PyRuntimeError::new_err)?;
    let list = PyList::empty(py);
    for row in rows {
        let d = PyDict::new(py);
        d.set_item("ip", row.ip)?;
        d.set_item("mac", row.mac)?;
        d.set_item("vendor", row.vendor)?;
        d.set_item("state", row.state)?;
        d.set_item("if_index", row.if_index)?;
        list.append(d)?;
    }
    Ok(list.unbind())
}

#[pyfunction]
fn apply_ipv6_address(
    py: Python<'_>,
    adapter_name: String,
    mode: String,
    ip_address: String,
    prefix: u8,
    gateway: String,
) -> PyResult<()> {
    py.allow_threads(move || {
        net::apply_ipv6_address(&adapter_name, &mode, &ip_address, prefix, &gateway)
    })
    .map_err(PyRuntimeError::new_err)
}

#[pyfunction]
fn apply_ipv6_dns(
    py: Python<'_>,
    adapter_name: String,
    mode: String,
    dns_primary: String,
    dns_secondary: String,
) -> PyResult<()> {
    py.allow_threads(move || {
        net::apply_ipv6_dns(&adapter_name, &mode, &dns_primary, &dns_secondary)
    })
    .map_err(PyRuntimeError::new_err)
}

#[pyfunction]
fn apply_ipv4_address(
    py: Python<'_>,
    adapter_name: String,
    dhcp_enabled: bool,
    ip_address: String,
    subnet_mask: String,
    gateway: String,
) -> PyResult<()> {
    py.allow_threads(move || {
        net::apply_ipv4_address(
            &adapter_name,
            dhcp_enabled,
            &ip_address,
            &subnet_mask,
            &gateway,
        )
    })
    .map_err(PyRuntimeError::new_err)
}

#[pyfunction]
fn apply_ipv4_dns(
    py: Python<'_>,
    adapter_name: String,
    dns_dhcp: bool,
    dns_primary: String,
    dns_secondary: String,
) -> PyResult<()> {
    py.allow_threads(move || {
        net::apply_ipv4_dns(&adapter_name, dns_dhcp, &dns_primary, &dns_secondary)
    })
    .map_err(PyRuntimeError::new_err)
}

#[pymodule]
fn nettool_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("RANDOM_MAC_LABEL", oui::RANDOM_MAC_LABEL)?;
    m.add("UNKNOWN_VENDOR_LABEL", oui::UNKNOWN_VENDOR_LABEL)?;
    m.add_function(wrap_pyfunction!(core_version, m)?)?;
    m.add_function(wrap_pyfunction!(normalize_mac, m)?)?;
    m.add_function(wrap_pyfunction!(format_mac, m)?)?;
    m.add_function(wrap_pyfunction!(is_random_mac, m)?)?;
    m.add_function(wrap_pyfunction!(builtin_oui_count, m)?)?;
    m.add_function(wrap_pyfunction!(builtin_oui_dict, m)?)?;
    m.add_function(wrap_pyfunction!(load_custom_oui_file, m)?)?;
    m.add_function(wrap_pyfunction!(set_custom_oui_map, m)?)?;
    m.add_function(wrap_pyfunction!(lookup_vendor, m)?)?;
    m.add_function(wrap_pyfunction!(probe_icmp, m)?)?;
    m.add_function(wrap_pyfunction!(probe_arp, m)?)?;
    m.add_function(wrap_pyfunction!(probe_tcp, m)?)?;
    m.add_function(wrap_pyfunction!(ping_sweep, m)?)?;
    m.add_function(wrap_pyfunction!(tcp_scan, m)?)?;
    m.add_function(wrap_pyfunction!(query_adapters_win32, m)?)?;
    m.add_function(wrap_pyfunction!(query_ipv6_neighbors_win32, m)?)?;
    m.add_function(wrap_pyfunction!(apply_ipv4_address, m)?)?;
    m.add_function(wrap_pyfunction!(apply_ipv4_dns, m)?)?;
    m.add_function(wrap_pyfunction!(apply_ipv6_address, m)?)?;
    m.add_function(wrap_pyfunction!(apply_ipv6_dns, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_core_version_non_empty() {
        assert!(!core_version().is_empty());
    }
}
