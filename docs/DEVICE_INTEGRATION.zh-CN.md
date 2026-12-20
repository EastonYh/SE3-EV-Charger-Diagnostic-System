# SE-3 充电桩诊断控制台设备接入手册

本文面向把诊断装置固件接到 SE-3 控制台的嵌入式开发者。控制台是英文 Flask 应用，没有登录和鉴权，数据保存在进程内存里，重启即清空。下面每条 curl 都可直接复制，示例统一使用站点 `ST-KL`（KL Sentral）、充电桩 `C-09`（Bay 9）、诊断装置 `U-009` 和故障 `supply_trip`。

## 1. 连接方式与传输约定

服务只监听本机回环地址，默认 `http://127.0.0.1:8000`，可用环境变量 `PORT` 改端口，但不会监听 `0.0.0.0`。在 POSIX（Linux/macOS）上不设 `PORT` 直接运行 `python app.py` 即监听 8000；预览或演示可用 `PORT=8010 python app.py` 启动在 8010。Windows 的 `start_dashboard.cmd` 同样默认 8000，预览时可在 cmd 中先执行 `set PORT=8010`（PowerShell 用 `$env:PORT=8010`）再运行 `python app.py`。下文命令默认写 8000，改用 8010 时把端口替换即可。设备装置必须与 Flask 同机运行，在同机执行 curl；如果装置在另一台机器，先建立安全隧道，再让装置访问本地转发端口。

```sh
ssh -N -L 8000:127.0.0.1:8000 user@console-host
curl -sS http://127.0.0.1:8000/api/health
```

健康检查返回 `ok`、服务端 UTC 时间和版本号：

```json
{
  "ok": true,
  "time": "2026-12-18T02:20:00+00:00",
  "version": "0.2.0"
}
```

不要把 8000 端口直接映射到公网或局域网，服务没有鉴权、没有 TLS，任何能访问端口的人都能改状态、读图片和触发 Telegram 通知。生产网络里应由反向代理加身份校验后只对可信内网开放，这属于部署改造，不是当前实现自带的能力。

协议为 HTTP/1.1，请求和响应体均为 UTF-8 JSON（图片下载除外）。带 JSON 体的请求请显式发送 `Content-Type: application/json`。上报和状态接口即使漏写这个头也会按 JSON 解析，但 base64 图片接口要求 `application/json` 或 `application/octet-stream`，multipart 接口要求 `multipart/form-data`。所有时间由服务端生成，格式是带秒的 UTC ISO 8601，例如 `2026-12-18T02:31:07+00:00`，装置不要自带时间戳。

请求体硬上限为 32 MiB（`MAX_CONTENT_LENGTH` 与图片读取上限一致），超限返回 413 和 `{"ok":false,"error":"Request body too large (max 32 MB)"}`。错误响应统一为 `{"ok":false,"error":"..."}`。常见状态码为 400（JSON 不是对象、ID 或文本非法）、404（站点或告警不存在）、409（重复）、413（过大）、500（服务端异常）。未知的 `/api/` 路径同样返回 JSON 错误。

实体 ID 必须匹配 `^[A-Za-z0-9_-]{1,64}$`，最大 64 个字符。站点 ID 在站点之间唯一，充电桩 ID 在所有站点之间唯一，同一个充电桩 ID 不能注册到两个站点。

## 2. 先建站，再建桩

创建站点使用 `POST /api/stations`，`name` 必填，去首尾空白后 1 到 100 字符，且与已有站名忽略大小写后不能重复。成功返回 201。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/stations \
  -H 'Content-Type: application/json' \
  -d '{"id":"ST-KL","name":"KL Sentral"}'
```

```json
{
  "ok": true,
  "station": {
    "id": "ST-KL",
    "name": "KL Sentral"
  }
}
```

站点不存在时加桩返回 404 `{"ok":false,"error":"Station not found"}`。站点 ID 非法返回 400 `{"ok":false,"error":"station id must match ^[A-Za-z0-9_-]{1,64}$"}`，桩 ID 非法返回 400 `{"ok":false,"error":"charger id must match ^[A-Za-z0-9_-]{1,64}$"}`；站名缺失或不是字符串、为空、超过 100 字符分别返回 400 `name is required and must be a string`、`name must not be empty`、`name must be at most 100 characters`。重复返回 409，例如 `{"ok":false,"error":"Station ST-KL already exists"}`、`{"ok":false,"error":"Station name already exists"}`。注意路径中的 `station_id` 只做存在性查找，缺失即 404。

站内加桩使用 `POST /api/stations/<station_id>/chargers`，请求体 `id` 必填，`label` 和 `bay` 可选，二者若非空则必须是字符串且不超过 80 字符；类型错误返回 400（如 `label must be a string`、`bay must be a string`），超长返回 400（如 `label must be at most 80 characters`、`bay must be at most 80 characters`）。新桩初始 `status` 为 `unknown`，`last_seen` 和 `updated_at` 为 `null`，`site` 由站名生成，有 `bay` 时追加空格、长破折号（U+2014）、空格和 bay 值。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/stations/ST-KL/chargers \
  -H 'Content-Type: application/json' \
  -d '{"id":"C-09","label":"AC 7 kW","bay":"Bay 9"}'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "unknown",
    "metrics": {},
    "fault": null,
    "recommended_action": null,
    "last_seen": null,
    "updated_at": null
  }
}
```

同一桩 ID 再次注册时，如果该桩已归属某个站点，返回 409 `{"ok":false,"error":"Charger C-09 is already registered"}`，无论是否在同一站点；如果该桩只是未注册时先上报过状态（`station_id` 为 `null`），则按认领处理，返回 201 并把已有记录挂到本站点，而不是 409。重复创建同一 ID 的站点返回 409，站名重复也返回 409。网络超时后重试建站或建桩是安全的，收到 409 时读一次 `/api/state` 确认对象已存在即可，不要反复重试 400。`bay` 为空字符串时 `site` 就是站名本身。

## 3. 装置上报

心跳遥测使用 `POST /api/units/<unit_id>/telemetry`，成功返回 201。首次上报会创建装置记录，`id` 取路径并清理到 80 字符，`status` 固定为 `online`，`first_seen` 和 `last_seen` 由服务端写入。只识别 `charger_id`、`firmware` 以及 `power`、`link`、`camera`、`vitals` 四个嵌套对象中的已定义字段；未知字段（包括未知标量、未知嵌套键）和类型错误的值会被忽略且不回显。装置通过 `charger_id` 关联充电桩，首次心跳就应带上；未带时先创建未关联装置，后续遥测补上也可建立关联，`charger_id` 不要求对应已存在的桩。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/units/U-009/telemetry \
  -H 'Content-Type: application/json' \
  -d '{
    "charger_id": "C-09",
    "firmware": "0.1.0",
    "power": {"source": "mains", "battery_pct": 96, "input_voltage_v": 231.2},
    "link": {"lte_signal_dbm": -68, "carrier": "CelcomDigi", "transport": "lte"},
    "camera": {"state": "ok", "frames": 1204},
    "vitals": {"mcu_temp_c": 43.1, "uptime_s": 51240}
  }'
```

```json
{
  "ok": true,
  "unit": {
    "id": "U-009",
    "charger_id": "C-09",
    "status": "online",
    "firmware": "0.1.0",
    "first_seen": "2026-12-18T02:31:07+00:00",
    "battery_pct": 96,
    "power_source": "mains",
    "lte_signal_dbm": -68,
    "carrier": "CelcomDigi",
    "camera_state": "ok",
    "mcu_temp_c": 43.1,
    "uptime_s": 51240,
    "input_voltage_v": 231.2,
    "camera_frames": 1204,
    "transport": "lte",
    "last_seen": "2026-12-18T02:31:07+00:00"
  }
}
```

`power.source` 只接受 `mains`、`battery`、`unknown`，电量限制在 0 到 100，`camera.state` 只接受 `ok`、`degraded`、`offline`、`unknown`。装置和充电桩的 `last_seen` 是两个独立字段：装置的只由遥测刷新，充电桩的只由 `/api/chargers/<charger_id>/state` 上报刷新。前端分别判断，超过 90 秒未刷新即 stale；遥测心跳不会改写充电桩的 `last_seen` 或状态。关联装置 stale 时，界面只给充电桩增加提示并降低其排序，不会因此把充电桩自身的 `last_seen` 判为过期。装置应按 30 到 60 秒周期发心跳，至少每 90 秒一次；充电桩也应按类似周期上报状态。心跳停止不需要额外接口，界面会自动显示陈旧。

充电桩状态和告警使用旧接口 `POST /api/chargers/<charger_id>/state`，成功返回 201。该接口对已注册和未注册的桩都可用：未注册的桩首次上报时服务会创建 `station_id` 为 `null`、`bay` 为空字符串的未分配记录，`site` 取上报的 `site`；已注册的桩保留原归属、`bay` 和 `site`，上报里的 `site` 被忽略。下面示例按第 2 节已把 `C-09` 注册到 `ST-KL`（Bay 9）之后执行，所以正常充电返回 `station_id` 为 `ST-KL`、`bay` 为 `Bay 9`。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/chargers/C-09/state \
  -H 'Content-Type: application/json' \
  -d '{
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "status": "charging",
    "metrics": {"power_w": 6820, "voltage_v": 231.4, "current_a": 29.5, "plugged": true, "screen": "normal"}
  }'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "charging",
    "metrics": {
      "power_w": 6820,
      "voltage_v": 231.4,
      "current_a": 29.5,
      "plugged": true,
      "screen": "normal"
    },
    "fault": null,
    "recommended_action": null,
    "last_seen": "2026-12-18T02:35:20+00:00",
    "updated_at": "2026-12-18T02:35:20+00:00"
  }
}
```

如果某个桩是在未注册状态下先上报状态、后来才要归属站点，用相同 ID 调站内加桩接口即可认领。认领保留已上报的 `status`、`metrics`、`fault` 和 `last_seen`，写入 `station_id`、`bay` 和新的 `site`，`label` 仅在注册请求给了非空值时覆盖；该桩的进行中告警（`open`/`acked`）跟随到新站点和 `site`，已关闭告警保留原位置。已注册桩的归属和 `site` 不会被后续上报篡改，上报里的 `site` 会被忽略。认领成功返回 201 和新记录，响应结构与上节建桩相同，但状态是认领前的实际值。

故障上报把 `status` 设为 `faulted`，并在 `fault` 中给出 `class`、`title`、`summary`、`severity`、`evidence`，`evidence` 是字符串数组，最多 50 条，每条最多 1000 字符。`recommended_action` 包含 `role`、`urgency`（`immediate`、`soon`、`advisory`）和 `steps` 字符串数组。`class` 缺失时补 `unknown`，`severity` 缺失时补 `major`（前提是 `fault` 至少含一个可用字段；空对象等于没有故障）。只有 `faulted` 且带有效 `fault` 才会在服务端产生告警，同一桩同一故障类同时最多一条 `open` 或 `acked` 告警，重复上报不会新增，只有告警被恢复或换了故障类才能再产生新告警。`supply_trip` 的权威处置文本来自 `diagnosis/engine.py`，下面是照此填写的上报。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/chargers/C-09/state \
  -H 'Content-Type: application/json' \
  -d '{
    "status": "faulted",
    "metrics": {"power_w": 0, "voltage_v": 0, "current_a": 0, "plugged": true, "screen": "black"},
    "fault": {
      "class": "supply_trip",
      "title": "Charger supply tripped",
      "summary": "Site voltage is live at 231 V while the charger reads 0 V; the charger supply breaker has tripped.",
      "severity": "critical",
      "evidence": ["site_voltage: 231 V", "charger_voltage: 0 V", "site_peer: live"]
    },
    "recommended_action": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
        "Send an authorised electrician to test the charger supply and isolate the fault.",
        "Restore power only after the electrician confirms the supply is safe."
      ]
    }
  }'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "faulted",
    "metrics": {
      "power_w": 0,
      "voltage_v": 0,
      "current_a": 0,
      "plugged": true,
      "screen": "black"
    },
    "fault": {
      "class": "supply_trip",
      "title": "Charger supply tripped",
      "summary": "Site voltage is live at 231 V while the charger reads 0 V; the charger supply breaker has tripped.",
      "severity": "critical",
      "evidence": [
        "site_voltage: 231 V",
        "charger_voltage: 0 V",
        "site_peer: live"
      ]
    },
    "recommended_action": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
        "Send an authorised electrician to test the charger supply and isolate the fault.",
        "Restore power only after the electrician confirms the supply is safe."
      ]
    },
    "last_seen": "2026-12-18T02:40:02+00:00",
    "updated_at": "2026-12-18T02:40:02+00:00"
  }
}
```

告警对象在 `/api/state` 的 `alerts` 里，字段为 `id`（随机 `al-` 加 8 位十六进制）、`charger_id`、`station_id`、`site`、`fault_class`、`title`、`summary`、`severity`、`evidence`、`action`、`raised_at`、`status`；创建时就带 `acked_at: null` 和 `acked_by: null`，确认后填入这两个字段，恢复后多出 `resolved_at`。`action` 是告警产生时充电桩 `recommended_action` 的副本。

确认告警使用 `POST /api/alerts/<alert_id>/ack`，必须在告警恢复前完成。`by` 可选，默认 `operator`，去首尾空白后最长 80 字符。只有 `open` 会变成 `acked` 并写入 `acked_at`、`acked_by`；对已 `acked` 的告警重复确认返回 200 且不改字段；对已 `resolved` 的告警不做任何修改；未知告警返回 404 `{"ok":false,"error":"Alert not found"}`。确认不会让告警恢复，恢复仍依赖充电桩上报非故障状态。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/alerts/al-1a2b3c4d/ack \
  -H 'Content-Type: application/json' -d '{"by":"technician-01"}'
```

```json
{
  "ok": true,
  "alert": {
    "id": "al-1a2b3c4d",
    "charger_id": "C-09",
    "station_id": "ST-KL",
    "site": "KL Sentral — Bay 9",
    "fault_class": "supply_trip",
    "title": "Charger supply tripped",
    "summary": "...",
    "severity": "critical",
    "evidence": [
      "site_voltage: 231 V",
      "charger_voltage: 0 V",
      "site_peer: live"
    ],
    "action": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "..."
      ]
    },
    "raised_at": "2026-12-18T02:40:02+00:00",
    "status": "acked",
    "acked_at": "2026-12-18T02:46:30+00:00",
    "acked_by": "technician-01"
  }
}
```

恢复时把状态改成任意非 `faulted` 值即可，服务会清空 `fault` 和 `recommended_action`，并把该桩所有 `open`、`acked` 告警置为 `resolved` 且写入 `resolved_at`。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/chargers/C-09/state \
  -H 'Content-Type: application/json' \
  -d '{"status":"available","metrics":{"power_w":0,"voltage_v":231.2,"current_a":0,"plugged":false,"screen":"normal"}}'
```

```json
{
  "ok": true,
  "charger": {
    "id": "C-09",
    "site": "KL Sentral — Bay 9",
    "label": "AC 7 kW",
    "station_id": "ST-KL",
    "bay": "Bay 9",
    "status": "available",
    "metrics": {
      "power_w": 0,
      "voltage_v": 231.2,
      "current_a": 0,
      "plugged": false,
      "screen": "normal"
    },
    "fault": null,
    "recommended_action": null,
    "last_seen": "2026-12-18T02:52:11+00:00",
    "updated_at": "2026-12-18T02:52:11+00:00"
  }
}
```

`status` 仅接受 `available`、`charging`、`preparing`、`suspended`、`faulted`、`offline`、`unknown`，其他值被忽略并保留原状态。重复发送同一状态只刷新 `last_seen` 和 `updated_at`，不会重复产生事件或告警，所以状态上报和心跳都可以安全重试。

## 4. 图片证据与视觉预测

图片上传到 `POST /api/units/<unit_id>/images`，装置 ID 不需要预先存在，成功返回 201。multipart 形式使用字段 `image`，文件名必须带允许的扩展名 `.jpg`、`.jpeg`、`.png`、`.bmp`、`.webp`、`.tif`、`.tiff`，`meta` 是可选表单字段，值为 JSON 对象的字符串（解析失败或不是对象时按空对象处理）。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/units/U-009/images \
  -F 'image=@photo.jpg;type=image/jpeg' \
  -F 'meta={"charger_id":"C-09","captured_at":"2026-12-18T02:39:50Z","camera":"front"}'
```

```json
{
  "ok": true,
  "image": {
    "image_id": "a1b2c3d4e5f6",
    "unit_id": "U-009",
    "filename": "a1b2c3d4e5f6.jpg",
    "url": "/uploads/a1b2c3d4e5f6.jpg",
    "received_at": "2026-12-18T02:41:15+00:00",
    "content_type": "image/jpeg",
    "meta": {
      "charger_id": "C-09",
      "captured_at": "2026-12-18T02:39:50Z",
      "camera": "front"
    }
  },
  "prediction": {
    "status": "pending_model",
    "model": "placeholder-vision@0.0.0",
    "labels": [],
    "latency_ms": 0.012,
    "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
  }
}
```

JSON 形式使用 `image_base64`，可以是纯 base64，也可以是 `data:image/jpeg;base64,` 这类 data URI，服务会截掉前缀并忽略空白字符。此路径保存的文件扩展名固定为 `.jpg`。`meta` 必须是可选对象：清理器最多保留 50 个键，丢弃超过 80 字符或非字符串的键，字符串截断到 500 字符，列表最多保留 20 个标量项，嵌套对象会被丢弃且不会回显；`meta` 为空对象时响应里不出现 `meta` 字段。下面示例直接发送纯 base64（不带 data URI 前缀），字面量是一张 1×1 JPEG，用 `data:image/jpeg;base64,` 加同一串字符也可用。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/units/U-009/images \
  -H 'Content-Type: application/json' \
  -d '{"image_base64":"/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==","meta":{"charger_id":"C-09","source":"firmware"}}'
```

```json
{
  "ok": true,
  "image": {
    "image_id": "7c8d9e0f1a2b",
    "unit_id": "U-009",
    "filename": "7c8d9e0f1a2b.jpg",
    "url": "/uploads/7c8d9e0f1a2b.jpg",
    "received_at": "2026-12-18T02:42:30+00:00",
    "content_type": "image/jpeg",
    "meta": {
      "charger_id": "C-09",
      "source": "firmware"
    }
  },
  "prediction": {
    "status": "pending_model",
    "model": "placeholder-vision@0.0.0",
    "labels": [],
    "latency_ms": 0.009,
    "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
  }
}
```

缺少字段或格式错误返回 400，例如（multipart）`{"ok":false,"error":"Missing form field 'image'"}`、`{"ok":false,"error":"Image filename is required"}`、（JSON）`{"ok":false,"error":"image_base64 is required"}`、`{"ok":false,"error":"Unsupported image extension; allowed: .jpg .jpeg .png .bmp .webp .tif .tiff"}`、`{"ok":false,"error":"image_base64 is not valid base64"}`；空 multipart 文件返回 `{"ok":false,"error":"Image file is empty"}`，base64 解码后为空返回 `{"ok":false,"error":"Image data is empty"}`。请求体超过 32 MiB 或 base64 解码后超过上限返回 413。响应中的 `image_id` 是 12 位小写十六进制，文件名是它加扩展名。图片记录被截断为最近 200 条，`/api/state` 的 `images` 只列最近 50 条。

用 `GET /uploads/<filename>` 取图，例如：

```sh
curl -sS -D - -o C-09.jpg http://127.0.0.1:8000/uploads/7c8d9e0f1a2b.jpg
```

请将整个 `/uploads/…` 路径替换为本次上传响应中的 `image.url`。每次上传都会生成新文件名。

成功返回原始字节和下列关键响应头（`Date`、`Server` 等由服务器补充），文件为 160 字节：

```text
HTTP/1.1 200 OK
Content-Type: image/jpeg
Content-Length: 160
Cache-Control: no-store
X-Content-Type-Options: nosniff
Content-Disposition: inline; filename="7c8d9e0f1a2b.jpg"
```

文件名不符合 12 位十六进制加白名单扩展名，或文件不存在，返回 404 JSON `{"ok":false,"error":"Not found"}`。

视觉推理的真实调用链在同进程内。Flask 路由 `unit_images` 判断请求类型后进入 `_ingest_image_multipart` 或 `_ingest_image_json`，两者都调用 `_store_upload`。`_store_upload` 先把字节写入上传目录（默认 `data/uploads/`），生成 `image_id`、`filename`、`url` 和经过 `_safe_meta` 清理的 `meta`，然后在存储锁之外调用 `_run_inference(target, meta)`。`_run_inference` 的核心代码是 `raw = get_model().predict(image_path, meta)`，其中 `get_model()` 来自 `ml/inference.py`，返回进程级单例并首次加载。传入的 `image_path` 是磁盘上的 `Path` 对象，`meta` 是清理后的字典。目前 `get_model()` 返回 `PlaceholderVision`，它的 `predict` 不做任何图像分析，固定返回 `status` 为 `pending_model`、`model` 为 `placeholder-vision@0.0.0`、`labels` 为空、`note` 说明未接入真实模型，因此绝不会凭空给出标签或置信度。`_run_inference` 捕获所有异常并转成 `{"status":"error","model":"unknown","labels":[],"latency_ms":...,"note":"Vision model failed: ..."}`，模型失败不会让上传失败。随后 `_sanitize_prediction` 规范化输出，`status` 只允许 `ok`、`pending_model`、`error`，`labels` 最多 100 条，每条的 `confidence` 仅在为有限数字时保留，`bbox` 仅在为 4 个数字时保留，最后 `store.record_image` 写入记录并广播事件。以上代码已经存在，但真实视觉模型尚未接入，当前也没有独立的 ML HTTP 服务。模型输出只出现在图片响应的 `prediction` 和状态快照的图片摘要里，不会自动创建告警，也不会修改充电桩状态。

下面示例从项目根目录、在运行 Flask 的同一个 Python 解释器里调用 `get_model().predict` 和 `diagnose`，不需要 HTTP 服务，也不发起网络请求；路径应指向一张已上传到 `data/uploads/` 的图片，每次运行的 `latency_ms` 可能略有不同：

```python
import json
from pathlib import Path

from diagnosis.engine import diagnose
from ml.inference import get_model

prediction = get_model().predict(
    Path("data/uploads/7c8d9e0f1a2b.jpg"),
    {"charger_id": "C-09"},
)
result = diagnose({
    "fault_class": " supply_trip ",
    "evidence": ["site_voltage: 231 V"],
    "vision": prediction,
    "telemetry": {"metrics": {"power_w": 0}},
})
print(json.dumps(prediction, ensure_ascii=False, indent=2))
print(json.dumps(result, ensure_ascii=False, indent=2))
```

`prediction` 的结果：

```json
{
  "status": "pending_model",
  "model": "placeholder-vision@0.0.0",
  "labels": [],
  "latency_ms": 0.0,
  "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
}
```

`result` 的结果：

```json
{
  "status": "placeholder",
  "fault_class": "supply_trip",
  "severity": "critical",
  "confidence": null,
  "disposition": {
    "role": "Authorised electrician",
    "urgency": "immediate",
    "steps": [
      "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
      "Send an authorised electrician to test the charger supply and isolate the fault.",
      "Restore power only after the electrician confirms the supply is safe."
    ]
  },
  "note": "Placeholder diagnosis: the rule engine and vision fusion are not wired yet. The fault class is echoed from the evidence and severity / disposition are static table values; no confidence was computed."
}
```

## 5. 读取状态、事件流与运营动作

`GET /api/state` 返回完整快照，顶层有 `meta`、`chargers`、`stations`、`units`、`alerts`、`events`、`images`、`telegram`。`meta.counts` 只统计 `chargers`、`units`、`alerts_open`，`meta.vision` 描述模型状态。`stations` 是 `{id,name}` 数组。每个充电桩条目都带 `station_id`，未分配的为 `null`。事件最多返回 60 条，告警最多 100 条。

```sh
curl -sS http://127.0.0.1:8000/api/state
```

```json
{
  "meta": {
    "name": "EV Charger Diagnostic Console",
    "version": "0.2.0",
    "started_at": "2026-12-18T02:20:00+00:00",
    "now": "2026-12-18T02:45:10+00:00",
    "counts": {
      "chargers": 2,
      "units": 1,
      "alerts_open": 1
    },
    "vision": {
      "name": "placeholder-vision",
      "version": "0.0.0",
      "loaded": true,
      "state": "placeholder",
      "note": "Placeholder vision model: evidence images are stored but not analysed until a real model is wired in."
    }
  },
  "chargers": [
    {
      "id": "C-08",
      "site": "Sunway — Lot 3",
      "label": "",
      "station_id": null,
      "bay": "",
      "status": "available",
      "metrics": {},
      "fault": null,
      "recommended_action": null,
      "last_seen": "2026-12-18T02:44:55+00:00",
      "updated_at": "2026-12-18T02:44:55+00:00"
    },
    {
      "id": "C-09",
      "site": "KL Sentral — Bay 9",
      "label": "AC 7 kW",
      "station_id": "ST-KL",
      "bay": "Bay 9",
      "status": "faulted",
      "metrics": {
        "power_w": 0,
        "voltage_v": 0,
        "current_a": 0,
        "plugged": true,
        "screen": "black"
      },
      "fault": {
        "class": "supply_trip",
        "title": "Charger supply tripped",
        "summary": "...",
        "severity": "critical",
        "evidence": [
          "site_voltage: 231 V",
          "charger_voltage: 0 V",
          "site_peer: live"
        ]
      },
      "recommended_action": {
        "role": "Authorised electrician",
        "urgency": "immediate",
        "steps": [
          "..."
        ]
      },
      "last_seen": "2026-12-18T02:40:02+00:00",
      "updated_at": "2026-12-18T02:40:02+00:00"
    }
  ],
  "stations": [
    {
      "id": "ST-KL",
      "name": "KL Sentral"
    }
  ],
  "units": [
    {
      "id": "U-009"
    }
  ],
  "alerts": [
    {
      "id": "al-1a2b3c4d",
      "charger_id": "C-09",
      "station_id": "ST-KL",
      "site": "KL Sentral — Bay 9",
      "fault_class": "supply_trip",
      "title": "Charger supply tripped",
      "severity": "critical",
      "evidence": [
        "site_voltage: 231 V",
        "charger_voltage: 0 V",
        "site_peer: live"
      ],
      "action": {
        "role": "Authorised electrician",
        "urgency": "immediate",
        "steps": [
          "..."
        ]
      },
      "raised_at": "2026-12-18T02:40:02+00:00",
      "status": "open",
      "acked_at": null,
      "acked_by": null
    }
  ],
  "events": [],
  "images": [],
  "telegram": {}
}
```

上例为字段节选，`units`、`alerts`、`images`、`telegram` 在真实响应中字段完整，`events` 还会包含之前调用产生的记录；`images` 每一项只有 `image_id`、`unit_id`、`url`、`received_at`、`prediction_status`、`labels` 摘要字段。`GET /api/stream` 是 SSE，媒体类型 `text/event-stream`。连接后先收到 `retry: 3000` 和 `event: connected`，之后每次状态变更收到 `event: state`，其 `data` 是包含 `topic` 和 `reason` 的 JSON 对象，`reason` 可能是 `station`、`charger`、`unit`、`alert`、`image` 或 `clear`，空闲时每 15 秒发送 `: keep-alive` 注释行。没有事件编号和回放，断线后必须重新拉取 `/api/state`。

```sh
curl -sS -N http://127.0.0.1:8000/api/stream
```

```text
retry: 3000

event: connected
data: {"topic": "connected", "time": "2026-12-18T02:45:00+00:00"}

event: state
data: {"topic": "state", "reason": "charger"}

: keep-alive
```

告警确认使用 `POST /api/alerts/<alert_id>/ack`，必须在恢复前完成，字段规则和请求示例见第 3 节。确认不会恢复告警；充电桩上报非故障状态才会恢复，并把该桩所有 `open` 和 `acked` 告警置为 `resolved`。

诊断接口是 `POST /api/diagnosis/run`，请求体必须是 JSON 对象，前端发送 `fault_class`、`evidence`、`vision`、`telemetry` 四个字段，服务端只读取其中的 `fault_class` 字符串并忽略其余字段。已知故障类为 `emergency_stop`、`supply_trip`、`cable_damage`、`screen_frozen`、`hardware_fault`、`cable_drop`、`internet_loss`。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/diagnosis/run \
  -H 'Content-Type: application/json' \
  -d '{"fault_class":"supply_trip","evidence":["site_voltage: 231 V","charger_voltage: 0 V","site_peer: live"],"vision":{"labels":[],"status":"pending_model"},"telemetry":{"metrics":{"power_w":0,"voltage_v":0},"units":[]}}'
```

```json
{
  "ok": true,
  "result": {
    "status": "placeholder",
    "fault_class": "supply_trip",
    "severity": "critical",
    "confidence": null,
    "disposition": {
      "role": "Authorised electrician",
      "urgency": "immediate",
      "steps": [
        "Do not reset the breaker; keep the bay clear and mark the charger out of service.",
        "Send an authorised electrician to test the charger supply and isolate the fault.",
        "Restore power only after the electrician confirms the supply is safe."
      ]
    },
    "note": "Placeholder diagnosis: the rule engine and vision fusion are not wired yet. The fault class is echoed from the evidence and severity / disposition are static table values; no confidence was computed."
  }
}
```

`diagnose(evidence)` 的输入是请求体对象，输出即上面的 `result`。实现只做一步，取 `evidence.get("fault_class")` 去空白并转小写，命中静态表时给出 `severity` 和 `disposition`，未命中或缺失时返回 `fault_class` 为 `null`、`severity` 为 `unknown`、`disposition` 为 `null`，HTTP 状态仍为 200。`confidence` 永远是 `null`，没有规则引擎，没有视觉融合，也没有任何模型参与诊断。请求体不是对象返回 400 `{"ok":false,"error":"Request body must be a JSON object"}`。

演示数据接口 `GET /api/demo/scenarios` 返回 `{"ok":true,"scenarios":[{"id":"...","title":"...","description":"...","expected":"..."}]}`，四项均为英文字符串；当前清单为 `mixed`、`healthy` 加七个故障类（共 9 个），以该接口实际返回为准。`POST /api/demo/seed` 接受 `{"scenario":"<id>"}`，空请求体或空对象等价于原来的默认 `mixed`，返回格式保持 `{"ok":true,"seeded":{"units":4,"chargers":4}}`。未知场景返回 400 `{"ok":false,"error":"Unknown scenario"}`，非字符串或空字符串返回 400 `{"ok":false,"error":"scenario must be a non-empty string"}`。播种会先清空现有站点、充电桩、装置、告警、事件和图片记录，然后创建 3 个演示站点（`ST-KL`、`ST-PJ`、`ST-SJ`）并在其下注册 4 个桩（`C-01` 到 `C-04`）：`C-01`、`C-02` 属 `ST-KL`，`C-03` 属 `ST-PJ`，`C-04` 属 `ST-SJ`。播种出的桩归属于站点，磁盘上的上传文件不受影响。

```sh
curl -sS -X POST http://127.0.0.1:8000/api/demo/seed \
  -H 'Content-Type: application/json' -d '{"scenario":"mixed"}'
```

```json
{
  "ok": true,
  "seeded": {
    "units": 4,
    "chargers": 4
  }
}
```

## 6. 未来独立模型服务的协议建议（尚未实现）

当前 Flask 直接把 `image_path` 和 `meta` 传给同进程的 `predict`，没有独立 ML HTTP 服务，也没有任何代码会去调用外部模型；远程模型服务只是未来方案，尚未实现。若以后把模型拆成单独进程，建议让它只监听回环地址并提供一个 `POST /predict`。请求体为 `{"image_path":"/abs/path/a1b2c3d4e5f6.jpg","meta":{"charger_id":"C-09"}}`，响应为 `{"status":"ok","model":"vision@0.1.0","labels":[{"label":"screen_blackout","confidence":0.94,"bbox":[0,0,640,480]}],"latency_ms":118.2}`。`status` 只使用 `ok`、`pending_model`、`error`，`confidence` 必须是 0 到 1 的有限数字，`bbox` 必须是 `[x,y,w,h]` 四个数字，失败时返回 `status` 为 `error` 并在 `note` 里说明原因。下面的 `RemoteVision` 适配器继承 `ml/inference.py` 里的 `VisionModel`，从而获得 `load()`、`model_id`、`status()` 等生命周期接口，只需实现 `predict`。该代码仅用于说明协议，不应被当成已经上线的能力；当前 `get_model()` 仍固定返回 `PlaceholderVision`，必须修改 `ml/inference.py` 的模型选择逻辑后才会生效。

```python
import json, urllib.request

from ml.inference import VisionModel


class RemoteVision(VisionModel):
    name = "remote-vision"
    version = "0.1.0"
    state = "ready"
    note = ""

    def predict(self, image_path, meta=None):
        body = json.dumps({"image_path": str(image_path), "meta": meta or {}}).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:8100/predict", data=body,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            return {"status": "error", "model": self.model_id, "labels": [],
                    "latency_ms": 0.0, "note": "Vision model failed: %s" % exc}
        if not isinstance(raw, dict):
            return {"status": "error", "model": self.model_id, "labels": [],
                    "latency_ms": 0.0, "note": "Expected a JSON object"}
        raw.setdefault("model", self.model_id)
        raw.setdefault("latency_ms", 0.0)
        return raw
```

部署模型服务后，可在 `ml/inference.py` 定义该类，省略对自身的导入，把 `get_model()` 中的 `PlaceholderVision()` 改为 `RemoteVision()`，再重启 Flask。两个进程必须能访问同一上传目录。应将模型读取权限限制在该目录内。跨主机且无共享存储时，需另行通过经过身份验证的通道传输图片字节。

该适配器返回的字典仍会经过 `_sanitize_prediction`，协议字段不合法时会被降级或丢弃。它同样不会创建告警，预测结果仍需通过 `/api/diagnosis/run` 或人工流程转化为处置。

## 7. 心跳、重试与幂等小结

装置按 30 到 60 秒周期发送 `/api/units/U-009/telemetry`，充电桩按类似周期发送 `/api/chargers/C-09/state`。装置和充电桩各有独立的 `last_seen`：装置只由遥测刷新，充电桩只由 `/state` 上报刷新；任一方超过 90 秒没有自己的上报就会 stale，装置 stale 只在界面上提示并降低关联桩排序，不会刷新或覆盖充电桩的 `last_seen` 和状态。时间由服务端写入，装置无需自带时钟同步。重试策略上，遥测、充电桩状态和告警确认均可重复发送，服务端按 ID 合并，重复状态不会重复告警，重复确认不会改变已确认的告警；确认应在恢复前进行，恢复后告警不可再确认。建站和建桩只应在连接失败或 5xx 时重试，409 表示对象已存在，400 表示请求本身有错，不要原样重试。图片上传没有幂等键，超时重试会产生新的图片记录和文件，固件应自行去重或接受重复。SSE 断线后按 `retry: 3000` 重连，并在重连成功后重新拉取 `/api/state`。所有数据都在内存中，服务重启后站点、充电桩、告警、图片记录和事件都会丢失，固件应把注册顺序和必要的历史状态视为可重建的数据。
