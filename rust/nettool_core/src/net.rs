use std::collections::HashMap;
use std::net::Ipv4Addr;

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
        GetAdaptersAddresses, GAA_FLAG_INCLUDE_GATEWAYS, GAA_FLAG_INCLUDE_PREFIX,
        IP_ADAPTER_ADDRESSES_LH, IP_ADAPTER_DHCP_ENABLED,
    };
    use windows_sys::Win32::NetworkManagement::Ndis::IfOperStatusUp;
    use windows_sys::Win32::Networking::WinSock::{
        AF_INET, AF_UNSPEC, SOCKADDR_IN, SOCKET_ADDRESS,
    };
    use windows_sys::Win32::System::Registry::{
        RegCloseKey, RegEnumKeyExW, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_LOCAL_MACHINE,
        KEY_READ, REG_DWORD, REG_EXPAND_SZ, REG_MULTI_SZ, REG_SZ,
    };

    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    const IF_TYPE_LOOPBACK: u32 = 24;
    const PREFIX_ORIGIN_WELL_KNOWN: i32 = 2;
    const CLASS_KEY: &str =
        r"SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}";
    const TCPIP_IF_KEY: &str = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces";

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

                // Unicast IPv4
                let mut ip_address = String::new();
                let mut subnet_mask = String::new();
                let mut u = a.FirstUnicastAddress;
                while !u.is_null() {
                    let uc = &*u;
                    u = uc.Next;
                    if uc.PrefixOrigin == PREFIX_ORIGIN_WELL_KNOWN {
                        continue;
                    }
                    let cand = sockaddr_ipv4(&uc.Address);
                    if !cand.is_empty() {
                        ip_address = cand;
                        subnet_mask = prefix_to_mask(uc.OnLinkPrefixLength);
                        break;
                    }
                }

                // Gateway IPv4
                let mut gateway = String::new();
                let mut g = a.FirstGatewayAddress;
                while !g.is_null() {
                    let gc = &*g;
                    g = gc.Next;
                    let cand = sockaddr_ipv4(&gc.Address);
                    if !cand.is_empty() && cand != "0.0.0.0" {
                        gateway = cand;
                        break;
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
}

#[cfg(not(windows))]
mod win {
    use super::*;

    pub fn query_adapters_win32() -> Result<Vec<AdapterRecord>, String> {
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
}

pub use win::{apply_ipv4_address, apply_ipv4_dns, query_adapters_win32};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_prefix_to_mask_and_ipv4_validation() {
        assert_eq!(prefix_to_mask(24), "255.255.255.0");
        assert_eq!(prefix_to_mask(16), "255.255.0.0");
        assert_eq!(prefix_to_mask(32), "255.255.255.255");
        assert_eq!(prefix_to_mask(0), "0.0.0.0");
        assert!(is_valid_ipv4("192.168.50.1"));
        assert!(!is_valid_ipv4("192.168.001.1"));
        assert!(!is_valid_ipv4("999.1.1.1"));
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
    fn test_netsh_arg_builders_and_idempotency() {
        let dhcp = build_ipv4_netsh_args("區域連線 2", true, "", "", "").unwrap();
        assert!(dhcp.contains(&"source=dhcp".to_string()));
        assert!(dhcp.contains(&"name=區域連線 2".to_string()));

        let stat = build_ipv4_netsh_args(
            "區域連線 2",
            false,
            "192.168.1.100",
            "255.255.255.0",
            "192.168.1.1",
        )
        .unwrap();
        assert!(stat.contains(&"address=192.168.1.100".to_string()));
        assert!(stat.contains(&"gateway=192.168.1.1".to_string()));

        let dns_cmds = build_dns_netsh_commands("區域連線 2", false, "8.8.8.8", "1.1.1.1").unwrap();
        assert_eq!(dns_cmds.len(), 2);
        assert!(is_already_enabled_output("DHCP 已經在此介面上啟用。"));
        assert!(is_already_enabled_output("DHCP is already enabled on this interface."));
    }

    #[cfg(windows)]
    #[test]
    fn test_query_adapters_win32_live_readonly() {
        let list = query_adapters_win32().expect("GetAdaptersAddresses should succeed on Windows");
        assert!(!list.is_empty(), "expected at least one non-loopback adapter on Windows");
    }
}
