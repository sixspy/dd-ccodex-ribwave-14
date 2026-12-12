# 江岸发射台（RibWave）

**所属领域**：系统与存储  
**子方向**：畸形字节流 · RDS/UECP 广播分组块

值机登录后，在 RDS 组投喂里推进四块分组，到分组预览核对校验，再看正式播出册、废组匣和发射功率板。

## 一键起

```bash
docker compose up -d --build
```

浏览器打开 http://127.0.0.1:15224  
工号 `rib01`，口令 `rib01`

台面六页：登录、RDS组投喂、分组预览、正式播出册、废组匣、发射功率板。

本机不打包镜像时：

```bash
pip install -r requirements.txt
set PYTHONPATH=backend
uvicorn ribwave.app:app --host 127.0.0.1 --port 15211
```

库文件默认在 `data/ribwave.sqlite`。容器里用 `RIBWAVE_DB=/data/ribwave.sqlite`。

## 接口

- `POST /api/studio/login` 工号和口令
- `GET /api/studio/me`
- `GET /api/studio/reels`
- `POST /api/studio/push` 带号、十六进制、备注
- `POST /api/studio/decode`
- `GET /api/studio/on-air`
- `GET /api/studio/scrap`
- `GET /api/studio/power`

## UECP 功率控制帧（切口 14，甲路径：入口硬熔断）

UECP 帧除节目识别元素（MEC 0x01）外，另接发射功率控制元素 `MEC 0x1E`，数据六字节：
台址四字节 ASCII（如 `HILL`）加大端幅值两字节（瓦）。造帧见
`ribwave.domain.uecp_frame.build_power_frame`。

口径一次敲定、不甲乙并用：功率帧幅值高过台址执照上限时——

- 入口硬熔断，`/push` 返 `409`，超限帧丢弃，不进带轴、不进废组匣、不进任何缓冲草稿，正式播出册零净增；
- 超限读数如实落一根 `超执照` 功率针（功率板亮红、带禁播钉），绝不画成执照内绿；
- 该台址粘滞禁播：降幅到执照内的合规功率帧落 `平稳` 针并解锁前，这个台址的内容组推送一律 `409`；
- 合规功率帧只做计量（带轴判语 `metered`），功率帧本身永远不进正式播出册；
- 台址不在台账或没有执照底数的功率帧返 `422` 拒收。
