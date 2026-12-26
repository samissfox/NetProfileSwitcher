use std::collections::{HashMap, HashSet};
use std::net::{Ipv4Addr, Ipv6Addr};

use crate::oui;

#[derive(Debug, Clone)]
pub struct AdapterRecord {
    pub name: String,
    pub description: String,
    pub status: String,
    pub mac: String,
    pub if_index: u32,
    pub hardware: bool,
    pub dhcp_enabled: bool,
    pub ip_address: String,
    pub subnet_mask: String,
    pub gateway: String,
    pub dns_dhcp: bool,
    pub dns_servers: Vec<String>,
    pub vlan_supported: bool,
    pub vlan_id: Option<i32>,
    // IPv6 dual-stack fields
    pub ipv6_dhcp_enabled: bool,
    pub ipv6_address: String,
    pub ipv6_link_local: String,
    pub ipv6_prefix: u8,
    pub ipv6_gateway: String,
    pub ipv6_dns_dhcp: bool,
    pub ipv6_dns_servers: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct Ipv6NeighborRecord {
    pub ip: String,
    pub mac: String,
    pub vendor: String,
    pub state: &'static str,
    pub if_index: u32,
}

pub fn prefix_to_mask(prefix: u8) -> String {
    if prefix > 32 {
        return String::new();
    }
    let bits: u32 = if prefix == 0 {
        0
    } else {
        !0u32 << (32 - prefix)
    };
    let octets = bits.to_be_bytes();
    format!("{}.{}.{}.{}", octets[0], octets[1], octets[2], octets[3])
}

pub fn is_valid_ipv4(text: &str) -> bool {
    let s = text.trim();
    if s.is_empty() {
        return false;
    }
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 {
        return false;
    }
    for part in parts {
        if part.is_empty() || (part.len() > 1 && part.starts_with('0')) {
            return false;
        }
        if part.parse::<u8>().is_err() {
            return false;
        }
    }
    s.parse::<Ipv4Addr>().is_ok()
}

pub fn is_valid_ipv6(text: &str) -> bool {
    let s = text.trim().trim_start_matches('[').trim_end_matches(']');
    if s.is_empty() || !s.contains(':') {
        return false;
    }
    let base = s.split('%').next().unwrap_or(s);
    base.parse::<Ipv6Addr>().is_ok()
}

pub fn is_ipv6_link_local(addr: &Ipv6Addr) -> bool {
    let segs = addr.segments();
    (segs[0] & 0xffc0) == 0xfe80
}

fn parse_vlan_value(raw: &str) -> i32 {
    let txt = raw.trim();
    let lower = txt.to_ascii_lowercase();
    if lower.contains("disable")
        || lower.contains("none")
        || lower.contains("off")
        || lower.contains("untagged")
    {
        return 0;
    }
    let mut digits = String::new();
    let mut started = false;
    for ch in txt.chars() {
        if ch.is_ascii_digit() {
            digits.push(ch);
            started = true;
        } else if started {
            break;
        }
    }
    digits.parse::<i32>().unwrap_or(0)
}

fn pick_vlan_keyword<'a>(candidates: &'a [(String, String)]) -> Option<&'a str> {
    if candidates.is_empty() {
        return None;
    }
    for (kw, dn) in candidates {
        let kw_l = kw.trim().to_ascii_lowercase();
        let dn_l = dn.trim().to_ascii_lowercase();
        let dn_norm: String = dn_l.split_whitespace().collect::<Vec<_>>().join(" ");
        if kw_l == "vlanid" || kw_l == "*vlanid" || dn_norm == "vlan id" {
            return Some(kw.as_str());
        }
    }
    for (kw, dn) in candidates {
        let kw_l = kw.to_ascii_lowercase();
        let dn_l = dn.to_ascii_lowercase();
        if !kw_l.contains("priority") && !dn_l.contains("priority") {
            return Some(kw.as_str());
        }
    }
    Some(candidates[0].0.as_str())
}

fn is_already_enabled_output(output: &str) -> bool {
    let lowered = output.to_ascii_lowercase();
    lowered.contains("dhcp is already enabled")
        || lowered.contains("already enabled on this interface")
        || output.contains("已經在此介面上啟用")
}

fn is_ignorable_ipv6_cleanup_error(output: &str) -> bool {
    let lowered = output.to_ascii_lowercase();
    lowered.contains("element not found")
        || lowered.contains("not found")
        || lowered.contains("already exists")
        || output.contains("找不到元素")
        || output.contains("物件已存在")
}

fn sanitize_netsh_name(name: &str) -> Result<String, String> {
    let cleaned = name
        .replace('"', "")
        .replace('\r', "")
        .replace('\n', "")
        .trim()
        .to_string();
    if cleaned.is_empty() {
        return Err("網卡名稱是空的。".to_string());
    }
    Ok(cleaned)
}

fn build_ipv4_netsh_args(
    adapter_name: &str,
    dhcp_enabled: bool,
    ip_address: &str,
    subnet_mask: &str,
    gateway: &str,
) -> Result<Vec<String>, String> {
    let name = sanitize_netsh_name(adapter_name)?;
    let name_arg = format!("name={name}");
    if dhcp_enabled {
        return Ok(vec![
            "interface".into(),
            "ipv4".into(),
            "set".into(),
            "address".into(),
            name_arg,
            "source=dhcp".into(),
            "store=persistent".into(),
        ]);
    }
    let ip = ip_address.trim();
    let mask = subnet_mask.trim();
    if !is_valid_ipv4(ip) || !is_valid_ipv4(mask) {
        return Err("固定 IP 或子網路遮罩格式不正確。".to_string());
    }
    let gw = gateway.trim();
    let mut args = vec![
        "interface".into(),
        "ipv4".into(),
        "set".into(),
        "address".into(),
        name_arg,
        "source=static".into(),
        format!("address={ip}"),
        format!("mask={mask}"),
    ];
    if !gw.is_empty() {
        if !is_valid_ipv4(gw) {
            return Err("預設閘道格式不正確。".to_string());
        }
        args.push(format!("gateway={gw}"));
        args.push("gwmetric=1".into());
    } else {
        args.push("gateway=none".into());
    }
    args.push("store=persistent".into());
    Ok(args)
}

fn build_dns_netsh_commands(
    adapter_name: &str,
    dns_dhcp: bool,
    dns_primary: &str,
    dns_secondary: &str,
) -> Result<Vec<(Vec<String>, bool)>, String> {
    let name = sanitize_netsh_name(adapter_name)?;
    let name_arg = format!("name={name}");
    if dns_dhcp {
        return Ok(vec![(
            vec![
                "interface".into(),
                "ipv4".into(),
                "set".into(),
                "dnsservers".into(),
                name_arg,
                "source=dhcp".into(),
            ],
            true,
        )]);
    }
    let primary = dns_primary.trim();
    let secondary = dns_secondary.trim();
    if primary.is_empty() && secondary.is_empty() {
        return Ok(vec![(
            vec![
                "interface".into(),
                "ipv4".into(),
                "set".into(),
                "dnsservers".into(),
                name_arg,
                "source=static".into(),
                "address=none".into(),
                "validate=no".into(),
            ],
            false,
        )]);
    }
    if !is_valid_ipv4(primary) {
        return Err("主 DNS 格式不正確。".to_string());
    }
    let mut cmds = vec![(
        vec![
            "interface".into(),
            "ipv4".into(),
            "set".into(),
            "dnsservers".into(),
            name_arg.clone(),
            "source=static".into(),
            format!("address={primary}"),
            "validate=no".into(),
        ],
        false,
    )];
    if !secondary.is_empty() {
        if !is_valid_ipv4(secondary) {
            return Err("次 DNS 格式不正確。".to_string());
        }
        cmds.push((
            vec![
                "interface".into(),
                "ipv4".into(),
                "add".into(),
                "dnsservers".into(),
                name_arg,
                format!("address={secondary}"),
                "index=2".into(),
                "validate=no".into(),
            ],
            false,
        ));
    }
    Ok(cmds)
}

fn build_ipv6_static_args(
    adapter_name: &str,
    ip_address: &str,
    prefix: u8,
) -> Result<Vec<String>, String> {
    let name = sanitize_netsh_name(adapter_name)?;
    let ip = ip_address.trim();
    if !is_valid_ipv6(ip) {
        return Err("IPv6 位址格式不正確。".to_string());
    }
    if !(1..=128).contains(&prefix) {
        return Err("IPv6 前置長度必須介於 1 到 128。".to_string());
    }
    Ok(vec![
        "interface".into(),
        "ipv6".into(),
        "set".into(),
        "address".into(),
        format!("interface={name}"),
        format!("address={ip}/{prefix}"),
        "store=persistent".into(),
    ])
}

fn build_ipv6_route_args(
    adapter_name: &str,
    gateway: &str,
    action: &str,
) -> Result<Vec<String>, String> {
    let name = sanitize_netsh_name(adapter_name)?;
    let gw = gateway.trim();
    if !is_valid_ipv6(gw) {
        return Err("IPv6 預設閘道格式不正確。".to_string());
    }
    Ok(vec![
        "interface".into(),
        "ipv6".into(),
        action.into(),
        "route".into(),
        "prefix=::/0".into(),
        format!("interface={name}"),
        format!("nexthop={gw}"),
        "store=persistent".into(),
    ])
}

fn build_dns6_netsh_commands(
    adapter_name: &str,
    mode: &str,
    dns_primary: &str,
    dns_secondary: &str,
) -> Result<Vec<(Vec<String>, bool)>, String> {
    let m = mode.trim().to_ascii_lowercase();
    if m == "keep" {
        return Ok(Vec::new());
    }
    let name = sanitize_netsh_name(adapter_name)?;
    let name_arg = format!("name={name}");
    if m == "auto" {
        return Ok(vec![(
            vec![
                "interface".into(),
                "ipv6".into(),
                "set".into(),
                "dnsservers".into(),
                name_arg,
                "source=dhcp".into(),
            ],
            true,
        )]);
    }
    if m != "static" {
        return Err("IPv6 DNS 模式不正確。".to_string());
    }
    let primary = dns_primary.trim();
    let secondary = dns_secondary.trim();
    if primary.is_empty() && secondary.is_empty() {
        return Ok(vec![(
            vec![
                "interface".into(),
                "ipv6".into(),
                "set".into(),
                "dnsservers".into(),
                name_arg,
                "source=static".into(),
                "address=none".into(),
                "validate=no".into(),
            ],
            false,
        )]);
    }
    if !is_valid_ipv6(primary) {
        return Err("主 IPv6 DNS 格式不正確。".to_string());
    }
    let mut cmds = vec![(
        vec![
            "interface".into(),
            "ipv6".into(),
            "set".into(),
            "dnsservers".into(),
            name_arg.clone(),
            "source=static".into(),
            format!("address={primary}"),
            "validate=no".into(),
        ],
        false,
    )];
    if !secondary.is_empty() {
        if !is_valid_ipv6(secondary) {
            return Err("次 IPv6 DNS 格式不正確。".to_string());
        }
        cmds.push((
            vec![
                "interface".into(),
                "ipv6".into(),
                "add".into(),
                "dnsservers".into(),
                name_arg,
                format!("address={secondary}"),
                "index=2".into(),
                "validate=no".into(),
            ],
            false,
        ));
    }
    Ok(cmds)
}

#[cfg(windows)]
mod win {
    use super::*;
    use std::ffi::CStr;
    use std::os::windows::ffi::OsStrExt;
    use std::os::windows::process::CommandExt;
    use std::process::Command;

    use windows_sys::Win32::Foundation::{ERROR_BUFFER_OVERFLOW, ERROR_SUCCESS};
    use windows_sys::Win32::Globalization::{MultiByteToWideChar, CP_OEMCP};
    use windows_sys::Win32::NetworkManagement::IpHelper::{
        FreeMibTable, GetAdaptersAddresses, GetIpNetTable2, GAA_FLAG_INCLUDE_GATEWAYS,
        GAA_FLAG_INCLUDE_PREFIX, IP_ADAPTER_ADDRESSES_LH, IP_ADAPTER_DHCP_ENABLED,
        MIB_IPNET_TABLE2,
    };
    use windows_sys::Win32::NetworkManagement::Ndis::IfOperStatusUp;
    use windows_sys::Win32::Networking::WinSock::{
        AF_INET, AF_INET6, AF_UNSPEC, SOCKADDR_IN, SOCKADDR_IN6, SOCKET_ADDRESS,
    };
    use windows_sys::Win32::System::Registry::{
        RegCloseKey, RegEnumKeyExW, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_LOCAL_MACHINE,
        KEY_READ, REG_DWORD, REG_EXPAND_SZ, REG_MULTI_SZ, REG_SZ,
    };

    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    const IF_TYPE_LOOPBACK: u32 = 24;
    const PREFIX_ORIGIN_MANUAL: i32 = 1;
    const PREFIX_ORIGIN_WELL_KNOWN: i32 = 2;
    const SUFFIX_ORIGIN_RANDOM: i32 = 5;
    const CLASS_KEY: &str =
        r"SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}";
    const TCPIP_IF_KEY: &str = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces";
    const TCPIP6_IF_KEY: &str = r"SYSTEM\CurrentControlSet\Services\Tcpip6\Parameters\Interfaces";

    fn to_wide_null(s: &str) -> Vec<u16> {
        std::ffi::OsStr::new(s)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    }

    unsafe fn pwstr_to_string(ptr: *const u16) -> String {
        if ptr.is_null() {
            return String::new();
        }
        let mut len = 0usize;
        while *ptr.add(len) != 0 {
            len += 1;
        }
        String::from_utf16_lossy(std::slice::from_raw_parts(ptr, len))
    }

    unsafe fn sockaddr_ipv4(sa: &SOCKET_ADDRESS) -> String {
        if sa.lpSockaddr.is_null() {
            return String::new();
        }
        let sin = &*(sa.lpSockaddr as *const SOCKADDR_IN);
        if sin.sin_family != AF_INET {
            return String::new();
        }
        let b = sin.sin_addr.S_un.S_un_b;
        format!("{}.{}.{}.{}", b.s_b1, b.s_b2, b.s_b3, b.s_b4)
    }

    unsafe fn sockaddr_ipv6(sa: &SOCKET_ADDRESS) -> Option<Ipv6Addr> {
        if sa.lpSockaddr.is_null() {
            return None;
        }
        let family = *(sa.lpSockaddr as *const u16);
        if family != AF_INET6 {
            return None;
        }
        let sin6 = &*(sa.lpSockaddr as *const SOCKADDR_IN6);
        Some(Ipv6Addr::from(sin6.sin6_addr.u.Byte))
    }

    struct RegKeyGuard(HKEY);
    impl Drop for RegKeyGuard {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe {
                    RegCloseKey(self.0);
                }
            }
        }
    }

    fn reg_open(root: HKEY, subkey: &str) -> Option<RegKeyGuard> {
        let wide = to_wide_null(subkey);
        let mut hkey: HKEY = std::ptr::null_mut();
        let rc = unsafe { RegOpenKeyExW(root, wide.as_ptr(), 0, KEY_READ, &mut hkey) };
        if rc == ERROR_SUCCESS {
            Some(RegKeyGuard(hkey))
        } else {
            None
        }
    }

    fn reg_enum_subkeys(hkey: HKEY) -> Vec<String> {
        let mut out = Vec::new();
        let mut idx: u32 = 0;
        let mut buf = [0u16; 260];
        loop {
            let mut len = buf.len() as u32;
            let rc = unsafe {
                RegEnumKeyExW(
                    hkey,
                    idx,
                    buf.as_mut_ptr(),
                    &mut len,
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                )
            };
            if rc != ERROR_SUCCESS {
                break;
            }
            out.push(String::from_utf16_lossy(&buf[..len as usize]));
            idx += 1;
        }
        out
    }

    fn reg_query_string_or_dword(hkey: HKEY, value_name: &str) -> Option<String> {
        let wide_name = to_wide_null(value_name);
        let mut val_type: u32 = 0;
        let mut byte_len: u32 = 0;
        let rc = unsafe {
            RegQueryValueExW(
                hkey,
                wide_name.as_ptr(),
                std::ptr::null_mut(),
                &mut val_type,
                std::ptr::null_mut(),
                &mut byte_len,
            )
        };
        if rc != ERROR_SUCCESS || byte_len == 0 {
            return None;
        }
        let mut data = vec![0u8; byte_len as usize];
        let rc2 = unsafe {
            RegQueryValueExW(
                hkey,
                wide_name.as_ptr(),
                std::ptr::null_mut(),
                &mut val_type,
                data.as_mut_ptr(),
                &mut byte_len,
            )
        };
        if rc2 != ERROR_SUCCESS {
            return None;
        }
        data.truncate(byte_len as usize);
        match val_type {
            REG_DWORD if data.len() >= 4 => {
                let v = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
                Some(v.to_string())
            }
            REG_SZ | REG_EXPAND_SZ | REG_MULTI_SZ => {
                let u16s: Vec<u16> = data
                    .chunks_exact(2)
                    .map(|c| u16::from_le_bytes([c[0], c[1]]))
                    .collect();
                let s = String::from_utf16_lossy(&u16s);
                Some(s.trim_matches('\0').to_string())
            }
            _ => None,
        }
    }

    fn reg_query_dword(hkey: HKEY, value_name: &str) -> Option<u32> {
        let wide_name = to_wide_null(value_name);
        let mut val_type: u32 = 0;
        let mut val: u32 = 0;
        let mut byte_len: u32 = std::mem::size_of::<u32>() as u32;
        let rc = unsafe {
            RegQueryValueExW(
                hkey,
                wide_name.as_ptr(),
                std::ptr::null_mut(),
                &mut val_type,
                &mut val as *mut u32 as *mut u8,
                &mut byte_len,
            )
        };
        if rc == ERROR_SUCCESS && val_type == REG_DWORD {
            Some(val)
        } else {
            None
        }
    }

    fn read_registry_adapter_meta() -> HashMap<String, (bool, bool, Option<i32>)> {
        let mut meta = HashMap::new();
        let Some(root) = reg_open(HKEY_LOCAL_MACHINE, CLASS_KEY) else {
            return meta;
        };
        for sub in reg_enum_subkeys(root.0) {
            if !sub.chars().all(|c| c.is_ascii_digit()) {
                continue;
            }
            let Some(key) = reg_open(root.0, &sub) else {
                continue;
            };
            let Some(guid_raw) = reg_query_string_or_dword(key.0, "NetCfgInstanceId") else {
                continue;
            };
            let trimmed = guid_raw.trim().to_ascii_uppercase();
            if trimmed.is_empty() {
                continue;
            }
            let guid = if trimmed.starts_with('{') {
                trimmed
            } else {
                format!("{{{trimmed}}}")
            };

            let hardware = reg_query_dword(key.0, "Characteristics")
                .map(|c| (c & 0x4) != 0)
                .unwrap_or(false);

            let mut vlan_keys: Vec<(String, String)> = Vec::new();
            if let Some(params) = reg_open(key.0, r"Ndi\params") {
                for pname in reg_enum_subkeys(params.0) {
                    let pdesc = reg_open(params.0, &pname)
                        .and_then(|pk| reg_query_string_or_dword(pk.0, "ParamDesc"))
                        .unwrap_or_default();
                    if pname.to_ascii_lowercase().contains("vlan")
                        || pdesc.to_ascii_lowercase().contains("vlan")
                    {
                        vlan_keys.push((pname, pdesc));
                    }
                }
            }

            let (vlan_supported, vlan_id) = if let Some(picked) = pick_vlan_keyword(&vlan_keys) {
                let raw_val = reg_query_string_or_dword(key.0, picked).unwrap_or_else(|| "0".into());
                (true, Some(parse_vlan_value(&raw_val)))
            } else {
                (false, None)
            };

            meta.insert(guid, (hardware, vlan_supported, vlan_id));
        }
        meta
    }

    fn read_registry_static_dns(guid: &str) -> (bool, Vec<String>) {
        if guid.is_empty() {
            return (true, Vec::new());
        }
        let key_guid = if guid.starts_with('{') {
            guid.to_string()
        } else {
            format!("{{{guid}}}")
        };
        let path = format!("{TCPIP_IF_KEY}\\{key_guid}");
        let raw = reg_open(HKEY_LOCAL_MACHINE, &path)
            .and_then(|k| reg_query_string_or_dword(k.0, "NameServer"))
            .unwrap_or_default();
        let text = raw.trim();
        if text.is_empty() {
            return (true, Vec::new());
        }
        let servers: Vec<String> = text
            .split(|c: char| c == ',' || c == ';' || c.is_whitespace())
            .map(str::trim)
            .filter(|part| is_valid_ipv4(part))
            .map(ToString::to_string)
            .collect();
        (false, servers)
    }

    fn read_registry_static_dns_ipv6(guid: &str) -> (bool, Vec<String>) {
        if guid.is_empty() {
            return (true, Vec::new());
        }
        let key_guid = if guid.starts_with('{') {
            guid.to_string()
        } else {
            format!("{{{guid}}}")
        };
        let path = format!("{TCPIP6_IF_KEY}\\{key_guid}");
        let raw = reg_open(HKEY_LOCAL_MACHINE, &path)
            .and_then(|k| reg_query_string_or_dword(k.0, "NameServer"))
            .unwrap_or_default();
        let text = raw.trim();
        if text.is_empty() {
            return (true, Vec::new());
        }
        let servers: Vec<String> = text
            .split(|c: char| c == ',' || c == ';' || c.is_whitespace())
            .map(str::trim)
            .filter_map(|part| part.parse::<Ipv6Addr>().ok().map(|a| a.to_string()))
            .collect();
        (false, servers)
    }

    pub fn query_adapters_win32() -> Result<Vec<AdapterRecord>, String> {
        let flags = GAA_FLAG_INCLUDE_PREFIX | GAA_FLAG_INCLUDE_GATEWAYS;
        let mut size: u32 = 32_768;
        let mut buf = vec![0u8; size as usize];

        let mut rc = unsafe {
            GetAdaptersAddresses(
                AF_UNSPEC as u32,
                flags,
                std::ptr::null_mut(),
                buf.as_mut_ptr() as *mut IP_ADAPTER_ADDRESSES_LH,
                &mut size,
            )
        };
        if rc == ERROR_BUFFER_OVERFLOW {
            buf.resize(size as usize, 0);
            rc = unsafe {
                GetAdaptersAddresses(
                    AF_UNSPEC as u32,
                    flags,
                    std::ptr::null_mut(),
                    buf.as_mut_ptr() as *mut IP_ADAPTER_ADDRESSES_LH,
                    &mut size,
                )
            };
        }
        if rc != ERROR_SUCCESS {
            return Err(format!("GetAdaptersAddresses failed: {rc}"));
        }

        let reg_meta = read_registry_adapter_meta();
        let mut records = Vec::new();

        unsafe {
            let mut ptr = buf.as_ptr() as *const IP_ADAPTER_ADDRESSES_LH;
            while !ptr.is_null() {
                let a = &*ptr;
                ptr = a.Next;

                if a.IfType == IF_TYPE_LOOPBACK {
                    continue;
                }
                let name = pwstr_to_string(a.FriendlyName).trim().to_string();
                if name.is_empty() {
                    continue;
                }
                let description = pwstr_to_string(a.Description).trim().to_string();
                let status = if a.OperStatus == IfOperStatusUp {
                    "Up".to_string()
                } else {
                    "Disconnected".to_string()
                };

                let mac_len = (a.PhysicalAddressLength as usize).min(8);
                let mac = a.PhysicalAddress[..mac_len]
                    .iter()
                    .map(|b| format!("{b:02X}"))
                    .collect::<Vec<_>>()
                    .join("-");

                let guid_raw = if a.AdapterName.is_null() {
                    String::new()
                } else {
                    CStr::from_ptr(a.AdapterName as *const i8)
                        .to_string_lossy()
                        .trim()
                        .to_ascii_uppercase()
                };
                let guid = if guid_raw.is_empty() || guid_raw.starts_with('{') {
                    guid_raw
                } else {
                    format!("{{{guid_raw}}}")
                };

                let (hardware, vlan_supported, vlan_id) =
                    reg_meta.get(&guid).copied().unwrap_or((false, false, None));
                let dhcp_enabled = (a.Anonymous2.Flags & IP_ADAPTER_DHCP_ENABLED) != 0;

                // Unicast IPv4 + IPv6
                let mut ip_address = String::new();
                let mut subnet_mask = String::new();
                let mut ipv6_link_local = String::new();
                let mut ipv6_primary: Option<(Ipv6Addr, u8, i32, i32)> = None;
                let mut ipv6_fallback: Option<(Ipv6Addr, u8, i32, i32)> = None;

                let mut u = a.FirstUnicastAddress;
                while !u.is_null() {
                    let uc = &*u;
                    u = uc.Next;
                    if ip_address.is_empty() && uc.PrefixOrigin != PREFIX_ORIGIN_WELL_KNOWN {
                        let cand4 = sockaddr_ipv4(&uc.Address);
                        if !cand4.is_empty() {
                            ip_address = cand4;
                            subnet_mask = prefix_to_mask(uc.OnLinkPrefixLength);
                            continue;
                        }
                    }
                    if let Some(addr6) = sockaddr_ipv6(&uc.Address) {
                        if addr6.is_loopback() || addr6.is_unspecified() {
                            continue;
                        }
                        if is_ipv6_link_local(&addr6) {
                            if ipv6_link_local.is_empty() {
                                ipv6_link_local = addr6.to_string();
                            }
                            continue;
                        }
                        let tup = (addr6, uc.OnLinkPrefixLength, uc.PrefixOrigin, uc.SuffixOrigin);
                        // 優先挑選非隨機臨時位址（靜態手動優先，其次一般永久 Global/ULA）
                        if uc.PrefixOrigin == PREFIX_ORIGIN_MANUAL {
                            ipv6_primary = Some(tup);
                        } else if uc.SuffixOrigin != SUFFIX_ORIGIN_RANDOM {
                            if ipv6_primary.is_none() {
                                ipv6_primary = Some(tup);
                            }
                        } else if ipv6_fallback.is_none() {
                            ipv6_fallback = Some(tup);
                        }
                    }
                }

                let picked6 = ipv6_primary.or(ipv6_fallback);
                let (ipv6_address, ipv6_prefix, ipv6_dhcp_enabled) = match picked6 {
                    Some((addr6, pfx, origin, _)) => {
                        (addr6.to_string(), pfx, origin != PREFIX_ORIGIN_MANUAL)
                    }
                    None => (String::new(), 0u8, true),
                };

                // Gateway IPv4 + IPv6
                let mut gateway = String::new();
                let mut ipv6_gateway = String::new();
                let mut g = a.FirstGatewayAddress;
                while !g.is_null() {
                    let gc = &*g;
                    g = gc.Next;
                    if gateway.is_empty() {
                        let cand4 = sockaddr_ipv4(&gc.Address);
                        if !cand4.is_empty() && cand4 != "0.0.0.0" {
                            gateway = cand4;
                            continue;
                        }
                    }
                    if ipv6_gateway.is_empty() {
                        if let Some(gw6) = sockaddr_ipv6(&gc.Address) {
                            if !gw6.is_unspecified() {
                                ipv6_gateway = gw6.to_string();
                            }
                        }
                    }
                }

                // DNS IPv4
                let (dns_dhcp, static_dns) = read_registry_static_dns(&guid);
                let dns_servers = if dns_dhcp {
                    let mut list = Vec::new();
                    let mut d = a.FirstDnsServerAddress;
                    while !d.is_null() {
                        let dc = &*d;
                        d = dc.Next;
                        let cand = sockaddr_ipv4(&dc.Address);
                        if !cand.is_empty() && !list.contains(&cand) {
                            list.push(cand);
                        }
                    }
                    list
                } else {
                    static_dns
                };

                // DNS IPv6（過濾 Windows 預設無效站點本地 fec0:0:0:ffff::1~3）
                let (ipv6_dns_dhcp, static_dns6) = read_registry_static_dns_ipv6(&guid);
                let ipv6_dns_servers = if ipv6_dns_dhcp {
                    let mut list = Vec::new();
                    let mut d = a.FirstDnsServerAddress;
                    while !d.is_null() {
                        let dc = &*d;
                        d = dc.Next;
                        if let Some(d6) = sockaddr_ipv6(&dc.Address) {
                            let segs = d6.segments();
                            let is_win_placeholder =
                                segs[0] == 0xfec0 && segs[1] == 0 && segs[2] == 0 && segs[3] == 0xffff;
                            if !is_win_placeholder && !d6.is_unspecified() {
                                let s6 = d6.to_string();
                                if !list.contains(&s6) {
                                    list.push(s6);
                                }
                            }
                        }
                    }
                    list
                } else {
                    static_dns6
                };

                records.push(AdapterRecord {
                    name,
                    description,
                    status,
                    mac,
                    if_index: a.Anonymous1.Anonymous.IfIndex,
                    hardware,
                    dhcp_enabled,
                    ip_address,
                    subnet_mask,
                    gateway,
                    dns_dhcp,
                    dns_servers,
                    vlan_supported,
                    vlan_id,
                    ipv6_dhcp_enabled,
                    ipv6_address,
                    ipv6_link_local,
                    ipv6_prefix,
                    ipv6_gateway,
                    ipv6_dns_dhcp,
                    ipv6_dns_servers,
                });
            }
        }

        records.sort_by(|a, b| {
            (!a.hardware)
                .cmp(&(!b.hardware))
                .then_with(|| a.name.to_lowercase().cmp(&b.name.to_lowercase()))
        });
        Ok(records)
    }

    /// 讀取 Windows IPv6 鄰居探索表 (GetIpNetTable2 AF_INET6) 並即時補齊 OUI 廠牌。
    pub fn query_ipv6_neighbors_win32() -> Result<Vec<Ipv6NeighborRecord>, String> {
        let mut table_ptr: *mut MIB_IPNET_TABLE2 = std::ptr::null_mut();
        let rc = unsafe { GetIpNetTable2(AF_INET6, &mut table_ptr) };
        if rc != ERROR_SUCCESS || table_ptr.is_null() {
            return Err(format!("GetIpNetTable2(AF_INET6) failed: {rc}"));
        }

        let mut out = Vec::new();
        let mut seen: HashSet<(String, String)> = HashSet::new();
        unsafe {
            let count = (*table_ptr).NumEntries as usize;
            let first = (*table_ptr).Table.as_ptr();
            for i in 0..count {
                let row = &*first.add(i);
                if row.Address.si_family != AF_INET6 {
                    continue;
                }
                // NL_NEIGHBOR_STATE: 0=Unreachable, 1=Incomplete, 2=Probe, 3=Delay, 4=Stale, 5=Reachable, 6=Permanent
                let state_str = match row.State {
                    5 => "reachable",
                    4 => "stale",
                    3 => "delay",
                    2 => "probe",
                    6 => "permanent",
                    _ => continue,
                };
                let addr6 = Ipv6Addr::from(row.Address.Ipv6.sin6_addr.u.Byte);
                if addr6.is_multicast() || addr6.is_loopback() || addr6.is_unspecified() {
                    continue;
                }
                let plen = row.PhysicalAddressLength as usize;
                if plen != 6 {
                    continue;
                }
                let raw = &row.PhysicalAddress[..6];
                if raw == [0u8; 6] || raw == [0xFFu8; 6] {
                    continue;
                }
                let mac = format!(
                    "{:02X}-{:02X}-{:02X}-{:02X}-{:02X}-{:02X}",
                    raw[0], raw[1], raw[2], raw[3], raw[4], raw[5]
                );
                let ip = addr6.to_string();
                if !seen.insert((ip.clone(), mac.clone())) {
                    continue;
                }
                let vendor = oui::lookup_vendor(&mac, None);
                out.push(Ipv6NeighborRecord {
                    ip,
                    mac,
                    vendor,
                    state: state_str,
                    if_index: row.InterfaceIndex,
                });
            }
            FreeMibTable(table_ptr as *const _);
        }

        // Global/ULA 排前，Link-Local 排後
        out.sort_by(|a, b| {
            let a_ll = a.ip.starts_with("fe80:");
            let b_ll = b.ip.starts_with("fe80:");
            a_ll.cmp(&b_ll).then_with(|| a.ip.cmp(&b.ip))
        });
        Ok(out)
    }

    fn decode_oem(bytes: &[u8]) -> String {
        if bytes.is_empty() {
            return String::new();
        }
        if let Ok(utf8) = std::str::from_utf8(bytes) {
            return utf8.to_string();
        }
        unsafe {
            let needed = MultiByteToWideChar(
                CP_OEMCP,
                0,
                bytes.as_ptr(),
                bytes.len() as i32,
                std::ptr::null_mut(),
                0,
            );
            if needed <= 0 {
                return String::from_utf8_lossy(bytes).into_owned();
            }
            let mut wide = vec![0u16; needed as usize];
            let written = MultiByteToWideChar(
                CP_OEMCP,
                0,
                bytes.as_ptr(),
                bytes.len() as i32,
                wide.as_mut_ptr(),
                needed,
            );
            if written <= 0 {
                return String::from_utf8_lossy(bytes).into_owned();
            }
            String::from_utf16_lossy(&wide[..written as usize])
        }
    }

    fn run_netsh_args(args: &[String], ignore_already_enabled: bool) -> Result<(), String> {
        let output = Command::new("netsh")
            .args(args)
            .creation_flags(CREATE_NO_WINDOW)
            .output()
            .map_err(|e| format!("無法執行 netsh：{e}"))?;
        if output.status.success() {
            return Ok(());
        }
        let stdout = decode_oem(&output.stdout);
        let stderr = decode_oem(&output.stderr);
        let combined = format!("{stdout}\n{stderr}").trim().to_string();
        if ignore_already_enabled && is_already_enabled_output(&combined) {
            return Ok(());
        }
        if combined.is_empty() {
            Err(format!(
                "netsh 失敗（代碼 {}）",
                output.status.code().unwrap_or(-1)
            ))
        } else {
            Err(combined)
        }
    }

    fn clear_manual_ipv6_on_adapter(adapter_name: &str) {
        // 刪除現有手動設定的 IPv6 位址與預設路由（若本來就無靜態位址則略過）
        let escaped = adapter_name.replace('\'', "''");
        let ps = format!(
            "$n='{escaped}'; \
             Get-NetIPAddress -InterfaceAlias $n -AddressFamily IPv6 -PrefixOrigin Manual -ErrorAction SilentlyContinue | Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue; \
             Get-NetRoute -InterfaceAlias $n -DestinationPrefix '::/0' -ErrorAction SilentlyContinue | Where-Object {{ $_.Protocol -eq 'NetMgmt' }} | Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue"
        );
        let _ = Command::new("powershell.exe")
            .args(["-NoProfile", "-NonInteractive", "-Command", &ps])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
    }

    pub fn apply_ipv4_address(
        adapter_name: &str,
        dhcp_enabled: bool,
        ip_address: &str,
        subnet_mask: &str,
        gateway: &str,
    ) -> Result<(), String> {
        let args = build_ipv4_netsh_args(
            adapter_name,
            dhcp_enabled,
            ip_address,
            subnet_mask,
            gateway,
        )?;
        run_netsh_args(&args, dhcp_enabled)
    }

    pub fn apply_ipv4_dns(
        adapter_name: &str,
        dns_dhcp: bool,
        dns_primary: &str,
        dns_secondary: &str,
    ) -> Result<(), String> {
        let cmds = build_dns_netsh_commands(adapter_name, dns_dhcp, dns_primary, dns_secondary)?;
        for (args, ignore_enabled) in cmds {
            run_netsh_args(&args, ignore_enabled)?;
        }
        Ok(())
    }

    pub fn apply_ipv6_address(
        adapter_name: &str,
        mode: &str,
        ip_address: &str,
        prefix: u8,
        gateway: &str,
    ) -> Result<(), String> {
        let m = mode.trim().to_ascii_lowercase();
        if m == "keep" {
            return Ok(());
        }
        let name = sanitize_netsh_name(adapter_name)?;
        if m == "auto" {
            clear_manual_ipv6_on_adapter(&name);
            let args = vec![
                "interface".into(),
                "ipv6".into(),
                "set".into(),
                "interface".into(),
                format!("interface={name}"),
                "routerdiscovery=enabled".into(),
                "managedaddress=enabled".into(),
                "store=persistent".into(),
            ];
            run_netsh_args(&args, true)?;
            return Ok(());
        }
        if m != "static" {
            return Err("IPv6 模式不正確。".to_string());
        }
        clear_manual_ipv6_on_adapter(&name);
        let addr_args = build_ipv6_static_args(&name, ip_address, prefix)?;
        run_netsh_args(&addr_args, false)?;

        let gw = gateway.trim();
        if !gw.is_empty() {
            let add_args = build_ipv6_route_args(&name, gw, "add")?;
            if let Err(err) = run_netsh_args(&add_args, false) {
                if is_ignorable_ipv6_cleanup_error(&err) {
                    let set_args = build_ipv6_route_args(&name, gw, "set")?;
                    run_netsh_args(&set_args, false)?;
                } else {
                    return Err(err);
                }
            }
        }
        Ok(())
    }

    pub fn apply_ipv6_dns(
        adapter_name: &str,
        mode: &str,
        dns_primary: &str,
        dns_secondary: &str,
    ) -> Result<(), String> {
        let cmds = build_dns6_netsh_commands(adapter_name, mode, dns_primary, dns_secondary)?;
        for (args, ignore_enabled) in cmds {
            run_netsh_args(&args, ignore_enabled)?;
        }
        Ok(())
    }
}

#[cfg(not(windows))]
mod win {
    use super::*;

    pub fn query_adapters_win32() -> Result<Vec<AdapterRecord>, String> {
        Err("not windows".to_string())
    }

    pub fn query_ipv6_neighbors_win32() -> Result<Vec<Ipv6NeighborRecord>, String> {
        Err("not windows".to_string())
    }

    pub fn apply_ipv4_address(
        _adapter_name: &str,
        _dhcp_enabled: bool,
        _ip_address: &str,
        _subnet_mask: &str,
        _gateway: &str,
    ) -> Result<(), String> {
        Err("not windows".to_string())
    }

    pub fn apply_ipv4_dns(
        _adapter_name: &str,
        _dns_dhcp: bool,
        _dns_primary: &str,
        _dns_secondary: &str,
    ) -> Result<(), String> {
        Err("not windows".to_string())
    }

    pub fn apply_ipv6_address(
        _adapter_name: &str,
        _mode: &str,
        _ip_address: &str,
        _prefix: u8,
        _gateway: &str,
    ) -> Result<(), String> {
        Err("not windows".to_string())
    }

    pub fn apply_ipv6_dns(
        _adapter_name: &str,
        _mode: &str,
        _dns_primary: &str,
        _dns_secondary: &str,
    ) -> Result<(), String> {
        Err("not windows".to_string())
    }
}

pub use win::{
    apply_ipv4_address, apply_ipv4_dns, apply_ipv6_address, apply_ipv6_dns, query_adapters_win32,
    query_ipv6_neighbors_win32,
};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_prefix_to_mask_and_ipv4_ipv6_validation() {
        assert_eq!(prefix_to_mask(24), "255.255.255.0");
        assert_eq!(prefix_to_mask(16), "255.255.0.0");
        assert_eq!(prefix_to_mask(32), "255.255.255.255");
        assert_eq!(prefix_to_mask(0), "0.0.0.0");
        assert!(is_valid_ipv4("192.168.50.1"));
        assert!(!is_valid_ipv4("192.168.001.1"));
        assert!(is_valid_ipv6("2001:db8::1"));
        assert!(is_valid_ipv6("fe80::1%12"));
        assert!(!is_valid_ipv6("192.168.1.1"));
        assert!(is_ipv6_link_local(&"fe80::1".parse().unwrap()));
        assert!(!is_ipv6_link_local(&"2001:db8::1".parse().unwrap()));
    }

    #[test]
    fn test_vlan_parsing_and_keyword_priority() {
        assert_eq!(parse_vlan_value("Disabled"), 0);
        assert_eq!(parse_vlan_value("Untagged"), 0);
        assert_eq!(parse_vlan_value("10"), 10);
        assert_eq!(parse_vlan_value("VLAN 50"), 50);

        let cands = vec![
            ("PriorityVLANTag".into(), "Priority & VLAN".into()),
            ("*VlanID".into(), "VLAN ID".into()),
        ];
        assert_eq!(pick_vlan_keyword(&cands), Some("*VlanID"));
    }

    #[test]
    fn test_netsh_ipv4_and_ipv6_arg_builders() {
        let dhcp = build_ipv4_netsh_args("區域連線 2", true, "", "", "").unwrap();
        assert!(dhcp.contains(&"source=dhcp".to_string()));

        let v6_static = build_ipv6_static_args("區域連線 2", "2001:db8:10::50", 64).unwrap();
        assert!(v6_static.contains(&"ipv6".to_string()));
        assert!(v6_static.contains(&"address=2001:db8:10::50/64".to_string()));

        let v6_route = build_ipv6_route_args("區域連線 2", "fe80::1", "add").unwrap();
        assert!(v6_route.contains(&"prefix=::/0".to_string()));
        assert!(v6_route.contains(&"nexthop=fe80::1".to_string()));

        let dns6_cmds =
            build_dns6_netsh_commands("區域連線 2", "static", "2001:4860:4860::8888", "2606:4700:4700::1111")
                .unwrap();
        assert_eq!(dns6_cmds.len(), 2);
        assert!(build_dns6_netsh_commands("區域連線 2", "keep", "", "").unwrap().is_empty());
        assert!(is_already_enabled_output("DHCP 已經在此介面上啟用。"));
    }

    #[cfg(windows)]
    #[test]
    fn test_query_adapters_and_ipv6_neighbors_live_readonly() {
        let list = query_adapters_win32().expect("GetAdaptersAddresses should succeed on Windows");
        assert!(!list.is_empty(), "expected at least one non-loopback adapter on Windows");
        let _neighbors =
            query_ipv6_neighbors_win32().expect("GetIpNetTable2(AF_INET6) should succeed on Windows");
    }
}
