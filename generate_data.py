# -*- coding: utf-8 -*-
"""
generate_data.py  ——  批量生成矿山风险点模拟数据，直接写入 PostgreSQL 的 risk_point 表

用法：
    python generate_data.py          # 默认生成 100 条
    python generate_data.py 50       # 生成 50 条

连接参数与 main.py 保持一致：
    库 mine_inspection / 用户 admin / 密码 password123 / 端口 5432
唯一区别是 host 默认取 localhost —— main.py 里的 "db" 是 docker-compose 内部
服务名，在宿主机上跑脚本解析不了。需要覆盖时用环境变量：
    set DB_HOST=localhost
    set DB_PASSWORD=xxxx
（Linux/macOS 用 export）

字段自适应：
    脚本会先读 information_schema，按 risk_point 实际存在的列拼 INSERT。
    - 若有 latitude/longitude（或 lat/lon、lat/lng、x_coord/y_coord、coord_x/coord_y）
      这一对列，坐标写进数值列；
    - 若表里没有坐标列，坐标会以 “（39.362118°N, 112.431826°E）” 的形式追加到 location 里。
"""
import os
import random
import sys

import psycopg2
from psycopg2.extras import execute_values

# ---------------------------------------------------------------- 连接配置
DB_CONFIG = {
    "dbname": os.getenv("DB_NAME", "mine_inspection"),
    "user": os.getenv("DB_USER", "admin"),
    "password": os.getenv("DB_PASSWORD", "password123"),
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
}

TOTAL = int(sys.argv[1]) if len(sys.argv) > 1 else 100

# ---------------------------------------------------------------- 矿区基础数据
# 坐标取晋北某矿区一带，仅用于造数，不代表真实矿井位置
MINES = [
    {"name": "一号煤矿", "kind": "ug", "lat": 39.3621, "lon": 112.4318},
    {"name": "二号煤矿", "kind": "ug", "lat": 39.3405, "lon": 112.4826},
    {"name": "三号煤矿", "kind": "ug", "lat": 39.3877, "lon": 112.3944},
    {"name": "四号露天煤矿", "kind": "open", "lat": 39.4132, "lon": 112.5107},
    {"name": "选矿厂", "kind": "plant", "lat": 39.3728, "lon": 112.4562},
]

LEVELS = ["-120", "-250", "-380", "-450", "-520", "-650"]      # 开采水平（m）
FACES = ["1201", "1203", "1307", "2205", "2405", "2407", "3301", "3303"]  # 工作面编号
ELEVS = ["760", "800", "820", "860", "900", "940"]              # 露天台阶标高（m）

# 坐标抖动半径（度）：井工点集中于井田，露天/选矿厂范围更大
JITTER = {"ug": 0.010, "open": 0.020, "plant": 0.004}

# ---------------------------------------------------------------- 风险字典
# 结构：风险类型 -> [(地点模板, 地点类型, [该地点对应的风险名]), ...]
# 名称与地点成对出现，避免“主扇故障出现在掘进面”这类语义错配
# kind: ug=井工矿  open=露天矿  plant=选矿厂/尾矿库
CATALOG = {
    "顶板管理": [
        ("{mine}{level}m水平{face}综采工作面上隅角", "ug",
         ["上隅角顶板离层", "端头顶板破碎漏矸"]),
        ("{mine}{level}m水平{face}回风巷掘进迎头", "ug",
         ["掘进迎头片帮", "空顶作业超距"]),
        ("{mine}{level}m水平{face}运输巷交叉点", "ug",
         ["交叉点顶板破碎", "锚索支护失效"]),
        ("{mine}{level}m水平{face}采空区", "ug",
         ["采空区顶板大面积悬露", "强制放顶不到位"]),
    ],
    "瓦斯": [
        ("{mine}{level}m水平{face}采空区密闭墙前", "ug",
         ["密闭墙前瓦斯积聚超限", "闭墙漏气瓦斯外溢"]),
        ("{mine}井下瓦斯抽采泵站至{face}采面主管路", "ug",
         ["抽采管路法兰接口泄漏", "抽采瓦斯浓度不达标"]),
        ("{mine}{level}m水平{face}掘进工作面", "ug",
         ["掘进面瓦斯涌出异常", "瓦斯检查空班漏检"]),
        ("{mine}{level}m水平盲巷", "ug", ["盲巷瓦斯积聚"]),
    ],
    "水害": [
        ("{mine}{level}m水平{face}掘进工作面正前60m", "ug",
         ["老空区积水威胁掘进", "探放水钻孔导水"]),
        ("{mine}{level}m水平中央水泵房", "ug",
         ["水仓淤积排水能力下降", "排水泵备用能力不足"]),
        ("{mine}主斜井井口", "ug", ["地表水灌入井筒"]),
        ("{mine}{level}m水平{face}采空区", "ug", ["底板承压水突出"]),
    ],
    "火灾": [
        ("{mine}{level}m水平{face}采空区", "ug", ["采空区遗煤自燃"]),
        ("{mine}主斜井带式输送机机头驱动部", "ug",
         ["胶带摩擦生热", "胶带跑偏摩擦发热"]),
        ("{mine}{level}m水平井底车场变电所", "ug", ["电缆短路引燃"]),
        ("{mine}{level}m水平机电硐室", "ug", ["油料着火", "设备过载发热"]),
    ],
    "粉尘": [
        ("{mine}{level}m水平{face}综采工作面采煤机滚筒处", "ug",
         ["截割煤尘浓度超限"]),
        ("{mine}{level}m水平{face}转载点", "ug", ["转载点粉尘飞扬"]),
        ("{mine}{level}m水平{face}掘进工作面", "ug", ["干式打眼粉尘超标"]),
    ],
    "通风": [
        ("{mine}回风井主要通风机房", "ug",
         ["主要通风机单机运行无备用", "风机轴承温度超限"]),
        ("{mine}{level}m水平{face}局部通风机处", "ug",
         ["局部通风机循环风", "风筒漏风严重"]),
        ("{mine}{level}m水平{face}回风巷风门", "ug",
         ["风门漏风严重", "通风系统不独立"]),
    ],
    "机电": [
        ("{mine}{level}m水平3#配电点", "ug",
         ["电气设备失爆", "接地电阻超标"]),
        ("{mine}{level}m水平井底车场变电所", "ug",
         ["电缆绝缘老化短路", "漏电保护失效"]),
        ("{mine}主斜井井口候罐室", "ug",
         ["提升信号装置失灵", "应急照明失效"]),
    ],
    "提升运输": [
        ("{mine}副立井提升机房", "ug",
         ["提升钢丝绳断丝超标", "制动系统闸间隙超标"]),
        ("{mine}{level}m水平{face}轨道斜巷", "ug",
         ["斜巷跑车", "挡车栏失效"]),
        ("{mine}主斜井架空乘人装置600m段", "ug",
         ["钢丝绳脱轮", "急停装置失灵"]),
    ],
    "爆破": [
        ("{mine}{level}m水平2#岩巷掘进工作面", "ug",
         ["掘进爆破拒爆残炮", "爆破警戒距离不足"]),
        ("{mine}地面炸药库", "ug",
         ["雷管炸药混存", "库房防雷接地失效"]),
    ],
    "边坡": [
        ("{mine}北帮+{elev}m台阶", "open",
         ["台阶边坡滑移", "坡面裂缝扩展"]),
        ("{mine}南帮排土场", "open", ["排土场边坡失稳"]),
        ("{mine}东帮+{elev}m监测点", "open", ["边坡在线监测点失效"]),
    ],
    "尾矿库": [
        ("选矿厂尾矿库主坝坝顶", "plant",
         ["坝体浸润线偏高", "干滩长度不足"]),
        ("选矿厂尾矿库排洪隧洞进口", "plant", ["排洪系统淤堵"]),
        ("选矿厂尾矿库下游坝坡", "plant",
         ["坝体渗漏", "坝坡管涌"]),
    ],
    "中毒窒息": [
        ("{mine}{level}m水平{face}回风巷3#密闭墙内", "ug",
         ["密闭巷道内一氧化碳超限"]),
        ("{mine}{level}m水平盲巷", "ug", ["盲巷缺氧"]),
        ("{mine}{level}m水平机电硐室", "ug",
         ["硐室通风不良", "有害气体积聚"]),
    ],
    "冲击地压": [
        ("{mine}{level}m水平{face}孤岛工作面", "ug",
         ["孤岛工作面冲击地压危险"]),
        ("{mine}{level}m水平{face}卸压钻孔施工点", "ug",
         ["煤层钻孔卸压不到位"]),
    ],
    "地表塌陷": [
        ("{mine}{level}m水平{face}采空区对应地表", "ug",
         ["地表塌陷裂缝", "塌陷坑积水"]),
    ],
}

# 严重程度 1-5 加权（5=重大 4=较大 3=一般 2=低 1=轻微）
SEVERITY_WEIGHTS = {5: 18, 4: 30, 3: 30, 2: 17, 1: 5}
# 状态取值与 risk_point 表保持一致：active=处置中/未闭环，stable=稳定受控
STATUS_WEIGHTS = {"active": 55, "stable": 45}


# ---------------------------------------------------------------- 数据生成
def make_record(rng):
    """随机拼一条风险点记录（名称/地点/坐标/等级/状态）。"""
    risk_type = rng.choice(list(CATALOG))
    tpl, kind, names = rng.choice(CATALOG[risk_type])
    risk_name = rng.choice(names)

    mine = rng.choice([m for m in MINES if m["kind"] == kind])
    location = tpl.format(
        mine=mine["name"],
        level=rng.choice(LEVELS),
        face=rng.choice(FACES),
        elev=rng.choice(ELEVS),
    )

    jitter = JITTER[kind]
    lat = round(mine["lat"] + rng.uniform(-jitter, jitter), 6)
    lon = round(mine["lon"] + rng.uniform(-jitter, jitter), 6)

    severity = rng.choices(list(SEVERITY_WEIGHTS), weights=list(SEVERITY_WEIGHTS.values()))[0]
    status = rng.choices(list(STATUS_WEIGHTS), weights=list(STATUS_WEIGHTS.values()))[0]

    return {
        "risk_name": risk_name,
        "risk_type": risk_type,
        "location": location,
        "severity": severity,
        "current_status": status,
        "lat": lat,
        "lon": lon,
    }


def build_records(total):
    """生成 total 条，尽量避免 (名称, 地点) 完全重复。"""
    rng = random.Random()          # 想复现结果就换成 random.Random(2024)
    records, seen, attempts = [], set(), 0
    while len(records) < total and attempts < total * 50:
        attempts += 1
        rec = make_record(rng)
        key = (rec["risk_name"], rec["location"])
        if key in seen:
            continue
        seen.add(key)
        records.append(rec)
    if len(records) < total:
        print(f"[warn] 可选组合不足，只生成了 {len(records)} 条")
    return records


# ---------------------------------------------------------------- 表结构探测
COORD_PAIRS = [
    ("latitude", "longitude"),
    ("lat", "lon"),
    ("lat", "lng"),
    ("x_coord", "y_coord"),
    ("coord_x", "coord_y"),
]


def get_table_columns(cur):
    """返回 ({列名: {nullable, has_default}}, 坐标列对)。"""
    cur.execute("SELECT current_schema()")
    schema = cur.fetchone()[0] or "public"

    cur.execute(
        """
        SELECT column_name, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = 'risk_point'
        ORDER BY ordinal_position
        """,
        (schema,),
    )
    rows = cur.fetchall()
    if not rows:                       # search_path 没命中就退回 public
        cur.execute(
            """
            SELECT column_name, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'risk_point'
            ORDER BY ordinal_position
            """
        )
        rows = cur.fetchall()
    if not rows:
        raise RuntimeError("找不到 risk_point 表，请确认库名/模式是否正确")

    cols = {r[0]: {"nullable": r[1], "has_default": r[2] is not None} for r in rows}
    pair = next(((la, lo) for la, lo in COORD_PAIRS if la in cols and lo in cols), None)
    return cols, pair


def insert_records(records):
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cols, coord_pair = get_table_columns(cur)

            base_cols = ("risk_name", "risk_type", "location", "severity", "current_status")
            insert_cols = [c for c in base_cols if c in cols]
            missing = [c for c in base_cols if c not in cols]
            if missing:
                print(f"[warn] risk_point 缺少列：{', '.join(missing)}，将跳过对应字段")

            required = {c for c, meta in cols.items()
                        if meta["nullable"] == "NO" and not meta["has_default"] and c != "risk_id"}
            uncovered = required - set(insert_cols)
            if uncovered:
                raise RuntimeError(f"存在无默认值的必填列未赋值：{', '.join(sorted(uncovered))}")

            values = []
            for rec in records:
                row = [rec[c] for c in insert_cols]
                if coord_pair:
                    row.append(rec["lat"])
                    row.append(rec["lon"])
                else:                      # 没有坐标列就把坐标写进 location
                    row[insert_cols.index("location")] = (
                        f"{rec['location']}（{rec['lat']:.6f}°N, {rec['lon']:.6f}°E）"
                    )
                values.append(tuple(row))

            all_cols = insert_cols + (list(coord_pair) if coord_pair else [])
            sql = f"INSERT INTO risk_point ({', '.join(all_cols)}) VALUES %s"
            execute_values(cur, sql, values, page_size=200)
        conn.commit()
        print(f"[ok] 已插入 {len(values)} 条数据"
              f"（坐标写入：{' / '.join(coord_pair) if coord_pair else 'location 文本'}）")
        return len(values)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def print_summary(records):
    by_type, by_sev, by_status = {}, {}, {}
    for r in records:
        by_type[r["risk_type"]] = by_type.get(r["risk_type"], 0) + 1
        by_sev[r["severity"]] = by_sev.get(r["severity"], 0) + 1
        by_status[r["current_status"]] = by_status.get(r["current_status"], 0) + 1
    print("[summary] 类型：", "  ".join(f"{k}={v}" for k, v in sorted(by_type.items())))
    print("[summary] 等级：", "  ".join(f"{k}级={v}" for k, v in sorted(by_sev.items(), reverse=True)))
    print("[summary] 状态：", "  ".join(f"{k}={v}" for k, v in sorted(by_status.items())))


def main():
    records = build_records(TOTAL)
    print(f"[info] 生成 {len(records)} 条，连接 {DB_CONFIG['host']}:{DB_CONFIG['port']}/"
          f"{DB_CONFIG['dbname']} ...")
    inserted = insert_records(records)
    print_summary(records)
    return 0 if inserted == len(records) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except psycopg2.OperationalError as e:
        print(f"[error] 数据库连不上：{e}")
        print("        若 Postgres 跑在 docker-compose 里，宿主机请用 DB_HOST=localhost 且确认 5432 已映射；")
        print("        或直接在容器内执行：docker compose exec backend python generate_data.py")
        raise SystemExit(2)
    except Exception as e:                       # noqa: BLE001  顶层兜底，给出可读报错
        print(f"[error] {type(e).__name__}: {e}")
        raise SystemExit(1)
