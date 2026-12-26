use std::collections::HashMap;
use std::fs;
use std::io::Read;
use std::sync::{OnceLock, RwLock};

use flate2::read::ZlibDecoder;

pub const RANDOM_MAC_LABEL: &str = "隨機MAC/虛擬網卡";
pub const UNKNOWN_VENDOR_LABEL: &str = "未知廠牌";

static OUI_ZLIB_DATA: &[u8] = include_bytes!("../data/oui_ieee.zlib");
static BUILTIN_DB: OnceLock<HashMap<u32, String>> = OnceLock::new();
static CUSTOM_DB: OnceLock<RwLock<HashMap<u32, String>>> = OnceLock::new();

fn custom_store() -> &'static RwLock<HashMap<u32, String>> {
    CUSTOM_DB.get_or_init(|| RwLock::new(HashMap::new()))
}

#[inline]
fn is_hex_ascii(b: u8) -> bool {
    b.is_ascii_hexdigit()
}

#[inline]
fn is_laa_second_nibble(b: u8) -> bool {
    matches!(b, b'2' | b'6' | b'A' | b'E')
}

/// 去除冒號、連字號、點與空白並轉為大寫。
pub fn normalize_mac(mac: &str) -> String {
    let mut out = String::with_capacity(mac.len());
    for ch in mac.trim().chars() {
        if matches!(ch, ':' | '-' | '.' | ' ' | '\t' | '\r' | '\n') {
            continue;
        }
        out.push(ch.to_ascii_uppercase());
    }
    out
}

/// 將 12 碼 MAC 格式化為 XX-XX-XX-XX-XX-XX；格式不足或非合法十六進位時回傳原字串大寫。
pub fn format_mac(mac: &str) -> String {
    let cleaned = normalize_mac(mac);
    let bytes = cleaned.as_bytes();
    if bytes.len() == 12 && bytes.iter().all(|&b| is_hex_ascii(b)) {
        let mut out = String::with_capacity(17);
        for (idx, chunk) in bytes.chunks_exact(2).enumerate() {
            if idx > 0 {
                out.push('-');
            }
            out.push(chunk[0] as char);
            out.push(chunk[1] as char);
        }
        return out;
    }
    mac.trim().to_ascii_uppercase()
}

#[inline]
fn parse_oui_key(hex6: &str) -> Option<u32> {
    let bytes = hex6.as_bytes();
    if bytes.len() < 6 || !bytes[..6].iter().all(|&b| is_hex_ascii(b)) {
        return None;
    }
    u32::from_str_radix(&hex6[..6], 16).ok()
}

/// 檢查 MAC 第 2 個字元是否為 2 / 6 / A / E（Local Administered Bit = 1）。
pub fn is_random_mac(mac: &str) -> bool {
    let cleaned = normalize_mac(mac);
    let bytes = cleaned.as_bytes();
    if bytes.len() < 6 || !bytes[..6].iter().all(|&b| is_hex_ascii(b)) {
        return false;
    }
    is_laa_second_nibble(bytes[1])
}

/// 延遲解壓內建官方 IEEE OUI 資料庫（首次查詢才解壓，O(1) HashMap）。
pub fn builtin_db() -> &'static HashMap<u32, String> {
    BUILTIN_DB.get_or_init(|| {
        let mut decoder = ZlibDecoder::new(OUI_ZLIB_DATA);
        let mut raw = String::new();
        decoder
            .read_to_string(&mut raw)
            .expect("embedded IEEE OUI zlib payload must be valid");
        let mut map = HashMap::with_capacity(42_000);
        for line in raw.lines() {
            if let Some((hex, vendor)) = line.split_once('\t') {
                if hex.len() == 6 && hex != "000000" {
                    let b1 = hex.as_bytes()[1];
                    if !is_laa_second_nibble(b1) {
                        if let Ok(key) = u32::from_str_radix(hex, 16) {
                            map.insert(key, vendor.to_string());
                        }
                    }
                }
            }
        }
        map
    })
}

pub fn builtin_oui_count() -> usize {
    builtin_db().len()
}

/// 匯出完整 `{HEX6: Vendor}` 字典（供 Python 既有 API / 測試相容使用）。
pub fn builtin_oui_dict() -> HashMap<String, String> {
    let db = builtin_db();
    let mut out = HashMap::with_capacity(db.len());
    for (&key, vendor) in db {
        out.insert(format!("{key:06X}"), vendor.clone());
    }
    out
}

fn parse_csv_two_cols(line: &str) -> Option<(String, String)> {
    let mut cols: Vec<String> = Vec::with_capacity(2);
    let mut cur = String::new();
    let mut in_quotes = false;
    let mut chars = line.chars().peekable();
    while let Some(ch) = chars.next() {
        match ch {
            '"' => {
                if in_quotes && chars.peek() == Some(&'"') {
                    cur.push('"');
                    chars.next();
                } else {
                    in_quotes = !in_quotes;
                }
            }
            ',' if !in_quotes => {
                cols.push(cur);
                cur = String::new();
                if cols.len() >= 2 {
                    break;
                }
            }
            _ => cur.push(ch),
        }
    }
    if cols.len() < 2 {
        cols.push(cur);
    }
    if cols.len() < 2 {
        return None;
    }
    Some((cols[0].trim().to_string(), cols[1].trim().to_string()))
}

/// 讀取外掛 oui_custom.csv（格式：前6碼,廠牌名稱），檔案不存在時回傳空表。
pub fn load_custom_oui_file(path: &str) -> HashMap<String, String> {
    let Ok(raw) = fs::read_to_string(path) else {
        return HashMap::new();
    };
    let text = raw.strip_prefix('\u{feff}').unwrap_or(&raw);
    let mut loaded = HashMap::new();
    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let Some((first, vendor)) = parse_csv_two_cols(trimmed) else {
            continue;
        };
        if first.is_empty() || first.starts_with('#') || vendor.is_empty() {
            continue;
        }
        let cleaned = normalize_mac(&first);
        if cleaned.len() >= 6 && cleaned.as_bytes()[..6].iter().all(|&b| is_hex_ascii(b)) {
            loaded.insert(cleaned[..6].to_string(), vendor);
        }
    }
    loaded
}

/// 更新常駐於 Rust 記憶體的自訂 OUI 覆寫表，回傳載入筆數。
pub fn set_custom_oui_map(entries: &HashMap<String, String>) -> usize {
    let mut next = HashMap::with_capacity(entries.len());
    for (k, v) in entries {
        let cleaned = normalize_mac(k);
        let vendor = v.trim();
        if !vendor.is_empty() {
            if let Some(key) = parse_oui_key(&cleaned) {
                next.insert(key, vendor.to_string());
            }
        }
    }
    let count = next.len();
    if let Ok(mut guard) = custom_store().write() {
        *guard = next;
    }
    count
}

/// 依 MAC 位址查詢廠牌（O(1)）：
/// 1. 外掛自訂表優先（custom_override 若提供則優先於常駐表）
/// 2. 隨機 MAC（第 2 碼 2/6/A/E）→「隨機MAC/虛擬網卡」
/// 3. 內建官方 IEEE OUI 離線資料庫
/// 4. 查無資料 →「未知廠牌」
pub fn lookup_vendor(mac: &str, custom_override: Option<&HashMap<String, String>>) -> String {
    let cleaned = normalize_mac(mac);
    let Some(key) = parse_oui_key(&cleaned) else {
        return UNKNOWN_VENDOR_LABEL.to_string();
    };
    let oui_hex = &cleaned[..6];

    if let Some(custom) = custom_override {
        if let Some(v) = custom.get(oui_hex) {
            if !v.is_empty() {
                return v.clone();
            }
        }
    } else if let Ok(guard) = custom_store().read() {
        if let Some(v) = guard.get(&key) {
            return v.clone();
        }
    }

    if is_laa_second_nibble(cleaned.as_bytes()[1]) {
        return RANDOM_MAC_LABEL.to_string();
    }

    builtin_db()
        .get(&key)
        .cloned()
        .unwrap_or_else(|| UNKNOWN_VENDOR_LABEL.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_ieee_db_size_and_no_laa_entries() {
        let db = builtin_db();
        assert!(db.len() > 35_000, "expected >35000 IEEE OUIs, got {}", db.len());
        assert!(!db.contains_key(&0));
        for &k in db.keys() {
            let hex = format!("{k:06X}");
            assert!(!is_laa_second_nibble(hex.as_bytes()[1]), "LAA prefix leaked: {hex}");
        }
    }

    #[test]
    fn test_known_vendors_and_random_mac() {
        let empty = HashMap::new();
        assert_eq!(format_mac("c0:56:e3:11:22:33"), "C0-56-E3-11-22-33");
        assert_eq!(lookup_vendor("c0:56:e3:11:22:33", Some(&empty)), "Hikvision");
        assert_eq!(lookup_vendor("00-0f-fc-aa-bb-cc", Some(&empty)), "LILIN");
        assert_eq!(lookup_vendor("00.13.57.01.02.03", Some(&empty)), "SOYAL");
        assert_eq!(lookup_vendor("BC-24-11-01-02-03", Some(&empty)), "Proxmox/QEMU");
        assert_eq!(lookup_vendor("30-C5-99-00-00-01", Some(&empty)), "ASUS");
        assert_eq!(lookup_vendor("FC-AA-14-00-00-02", Some(&empty)), "Gigabyte");
        assert_eq!(lookup_vendor("DA-12-34-56-78-9A", Some(&empty)), RANDOM_MAC_LABEL);
        assert_eq!(lookup_vendor("00-00-00-11-22-33", Some(&empty)), UNKNOWN_VENDOR_LABEL);
        assert_eq!(lookup_vendor("invalid", Some(&empty)), UNKNOWN_VENDOR_LABEL);
    }

    #[test]
    fn test_custom_override_takes_priority() {
        let mut custom = HashMap::new();
        custom.insert("C056E3".to_string(), "自訂監控主機".to_string());
        custom.insert("000000".to_string(), "廠內設備A".to_string());
        assert_eq!(lookup_vendor("C0-56-E3-11-22-33", Some(&custom)), "自訂監控主機");
        assert_eq!(lookup_vendor("00-00-00-22-33-44", Some(&custom)), "廠內設備A");
    }
}
