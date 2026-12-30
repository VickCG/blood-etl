"""An invented two-city directory, its lookup policy and the resolutions it must give."""
import json

from policy_data import POLICY, bound_file, build_policy_attempt

UNIT_TYPES = [
    ("tỉnh", "city", "province"), ("thành phố", "city", "municipality"),
    ("tp", "city", "municipality"), ("thành phố", "district", "provincial_city"),
    ("tp", "district", "provincial_city"), ("quận", "district", "urban_district"),
    ("q", "district", "urban_district"), ("huyện", "district", "rural_district"),
    ("h", "district", "rural_district"), ("thị xã", "district", "town"),
    ("tx", "district", "town"), ("phường", "ward", "ward"), ("p", "ward", "ward"),
    ("xã", "ward", "commune"), ("x", "ward", "commune"), ("thị trấn", "ward", "township"),
    ("tt", "ward", "township"), ("đặc khu", "ward", "special_zone"),
]

LOOKUPS = ("""\
lookups:
  - from: address
    operation: resolve_hierarchy
    table: divisions
    aliases: aliases
    into: division_codes
    country: VN
    glued_numbers: [p, q]
    glued_names: {tpbm: "tp bm"}
    postal_code_digits: [5, 6]
    unit_types:
""" + "".join(f"      - {{prefix: {json.dumps(prefix, ensure_ascii=False)}, level: {level}, "
              f"kind: {kind}}}\n" for prefix, level, kind in UNIT_TYPES))

LOOKUP_POLICY = POLICY + LOOKUPS


def city(code, name, kind="province"):
    return dict(level="city", state="current", code=code, name=name, kind=kind)


def ward(code, city_code, name, kind="ward"):
    return dict(level="ward", state="current", code=code, cityCode=city_code, name=name, kind=kind)


def former(level, code, name, kind, **facts):
    return dict(state="former", level=level, code=code, name=name, kind=kind,
                aliases=facts.get("aliases", []), parentCode=facts.get("parent"),
                cityCode=facts["city"], successorWardCodes=facts.get("successors", []))


DIVISIONS = [
    city("01", "Bến Mây", "municipality"), city("02", "Cồn Gió"),
    ward("10001", "01", "An Ngói"), ward("10002", "01", "Vườn Thị"),
    ward("20001", "02", "An Ngói"), ward("20002", "02", "Bãi Sậy", "commune"),
    ward("20003", "02", "Đồng Cói - Tây"),
    former("province", "80", "Bến Mây", "municipality", city="01"),
    former("district", "801", "Gò Nổi", "urban_district", city="01", parent="80",
           aliases=["Quận Nổi Cũ"], successors=["10001", "10002"]),
    former("ward", "80101", "1", "ward", city="01", parent="801", successors=["10001"]),
    former("ward", "80102", "Cây Me", "ward", city="01", parent="801", successors=["10002"]),
    former("district", "802", "Mương Đào", "rural_district", city="01", parent="80",
           successors=["10002"]),
    former("ward", "80201", "Lò Vôi", "commune", city="01", parent="802",
           successors=["10002"]),
    former("province", "81", "Sông Cạn", "province", city="02"),
    former("district", "811", "Mương Đào", "rural_district", city="02", parent="81",
           successors=["20001", "20002", "20003"]),
    former("ward", "81101", "Lò Vôi", "commune", city="02", parent="811",
           successors=["20002", "20001"]),
    former("ward", "81102", "Chợ Cũ", "township", city="02", parent="811",
           successors=["20002"]),
    former("district", "812", "Rạch Dừa", "town", city="02", parent="81",
           successors=["20002"]),
]

ALIASES = [dict(cityCode="01", alias="BM")]


def expected(status, city_code=None, ward_code=None, candidates=(), evidence=(None, None, None)):
    level = None if city_code is None else "ward" if ward_code else "city"
    return dict(status=status, country="VN", level=level, code=ward_code or city_code,
                parent=city_code if ward_code else None, candidates=list(candidates),
                revision="directory-1",
                evidence=dict(zip(("city", "district", "ward"), evidence)))


def ward_of(city_code, ward_code, *evidence):
    return expected("ward", city_code, ward_code, evidence=evidence)


CASES = [
    ("exact", "12 Đường Cũ, Phường An Ngói, Bến Mây",
     ward_of("01", "10001", "bến mây", None, "phường an ngói")),
    ("unaccented", "12 duong cu, phuong an ngoi, ben may",
     ward_of("01", "10001", "ben may", None, "phuong an ngoi")),
    ("abbreviated", "P. Vườn Thị, Q. Gò Nổi, TP Bến Mây",
     ward_of("01", "10002", "tp bến mây", "q gò nổi", "p vườn thị")),
    ("leading-zero", "Phường 01, Quận Gò Nổi, Bến Mây",
     ward_of("01", "10001", "bến mây", "quận gò nổi", "phường 1")),
    ("aliases", "P1, Quận Nổi Cũ, BM",
     ward_of("01", "10001", "bm", "quận nổi cũ", "p 1")),
    ("split", "Xã Lò Vôi, Huyện Mương Đào, Tỉnh Sông Cạn",
     expected("ambiguous", "02", candidates=["20002", "20001"],
              evidence=("tỉnh sông cạn", "huyện mương đào", "xã lò vôi"))),
    ("district-tie", "Xã Lò Vôi, Huyện Mương Đào", expected("ambiguous")),
    ("tie-broken", "Thị trấn Chợ Cũ, Huyện Mương Đào",
     ward_of("02", "20002", None, "huyện mương đào", "thị trấn chợ cũ")),
    ("one-successor", "Thị xã Rạch Dừa, Sông Cạn",
     ward_of("02", "20002", "sông cạn", "thị xã rạch dừa", None)),
    ("district-only", "Huyện Mương Đào, Cồn Gió",
     expected("ambiguous", "02", candidates=["20001", "20002", "20003"],
              evidence=("cồn gió", "huyện mương đào", None))),
    ("no-city", "Phường An Ngói", expected("unresolved")),
    ("absent", "7 Đường Xa", expected("unresolved")),
    ("hyphenated", "2 Đường Lúa, Phường Đồng Cói - Tây, Cồn Gió",
     ward_of("02", "20003", "cồn gió", None, "phường đồng cói tây")),
    ("hyphen-split", "2 Đường Lúa - Xã Bãi Sậy - Cồn Gió",
     ward_of("02", "20002", "cồn gió", None, "xã bãi sậy")),
    ("run-on", "8 Đường Bãi, Phường Vườn Thị Bến Mây",
     ward_of("01", "10002", "bến mây", None, "phường vườn thị")),
    ("noise", "1 Đường Hoa (gần chợ, Cồn Gió), Phường An Ngói, Bến Mây 700000",
     ward_of("01", "10001", "bến mây", None, "phường an ngói")),
    ("country-suffix", "Phường An Ngói, Cồn Gió, Việt Nam",
     ward_of("02", "20001", "cồn gió", None, "phường an ngói")),
    ("wrong-city", "Phường Vườn Thị, Cồn Gió",
     expected("city", "02", evidence=("cồn gió", None, None))),
]


def json_lines(rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()


def reference(attempt, table, data, revision="directory-1"):
    return dict(table=table, revision=revision, **bound_file(attempt, f"{table}.jsonl", data))


def build_lookup_attempt(root, name, rows, **options):
    divisions = options.pop("divisions", None)
    aliases = options.pop("aliases", None)
    divisions = json_lines(DIVISIONS) if divisions is None else divisions
    aliases = json_lines(ALIASES) if aliases is None else aliases
    options.setdefault("policy", LOOKUP_POLICY)
    attempt = build_policy_attempt(root, name, rows, **options)
    attempt.job["references"] = [reference(attempt, "divisions", divisions),
                                 reference(attempt, "aliases", aliases)]
    attempt.write_job(attempt.job)
    return attempt
