mod oui;

use std::collections::HashMap;
use pyo3::prelude::*;

/// 回傳 Rust 核心模組版本號（供煙霧測試與診斷使用）。
#[pyfunction]
fn core_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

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
