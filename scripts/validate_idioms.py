"""複数セル建築イディオムカタログ（idioms/*.yaml）のスキーマおよび整合性検証スクリプト。"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """YAML マッピング内の重複キーを拒否するローダー。"""


def _construct_unique_mapping(
    loader: yaml.SafeLoader, node: yaml.nodes.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _load_yaml_strict(path: Path) -> Any:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeySafeLoader)


def _check_finite_numbers(value: Any, prefix: str, errors: list[str]) -> None:
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        errors.append(f"{prefix}: NaN/Infinity は許可されていません")
    elif isinstance(value, dict):
        for k, v in value.items():
            _check_finite_numbers(v, f"{prefix}.{k}" if prefix else str(k), errors)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check_finite_numbers(v, f"{prefix}[{i}]", errors)


def _bounds_valid(bounds: list[list[int]]) -> bool:
    (x1, y1, z1), (x2, y2, z2) = bounds
    return x1 <= x2 and y1 <= y2 and z1 <= z2


def _bounds_within(inner: list[list[int]], outer: list[list[int]]) -> bool:
    (ix1, iy1, iz1), (ix2, iy2, iz2) = inner
    (ox1, oy1, oz1), (ox2, oy2, oz2) = outer
    return ox1 <= ix1 and ix2 <= ox2 and oy1 <= iy1 and iy2 <= oy2 and oz1 <= iz1 and iz2 <= oz2


def _bounds_overlap(a: list[list[int]], b: list[list[int]]) -> bool:
    (ax1, ay1, az1), (ax2, ay2, az2) = a
    (bx1, by1, bz1), (bx2, by2, bz2) = b
    return ax1 <= bx2 and bx1 <= ax2 and ay1 <= by2 and by1 <= ay2 and az1 <= bz2 and bz1 <= az2


def _existing_modules(root: Path) -> set[str]:
    modules_dir = root / "modules"
    if not modules_dir.is_dir():
        return set()
    return {
        f"{path.parent.name}.{path.stem}"
        for path in modules_dir.glob("*/*.json")
    }


def validate_idiom_catalogs(root: Path) -> list[str]:
    """リポジトリルート配下の idioms/*.yaml を検証し、エラー一覧を返す。"""
    errors: list[str] = []
    schema_path = root / "schemas" / "idiom-catalog.schema.json"
    if not schema_path.is_file():
        return [f"{schema_path}: スキーマファイルが見つかりません"]

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)

    styles_dir = root / "styles"
    idioms_dir = root / "idioms"
    if not idioms_dir.is_dir():
        return [f"{idioms_dir}: idioms ディレクトリが見つかりません"]

    expected_styles = (
        {path.stem for path in styles_dir.glob("*.yaml")}
        if styles_dir.is_dir()
        else set()
    )
    catalog_files = sorted(idioms_dir.glob("*.yaml"))
    actual_styles = {path.stem for path in catalog_files}

    for missing in sorted(expected_styles - actual_styles):
        errors.append(f"idioms/{missing}.yaml: 既存様式 {missing!r} に対応するイディオム定義が不足しています")
    for extra in sorted(actual_styles - expected_styles):
        errors.append(f"idioms/{extra}.yaml: 対応する styles/{extra}.yaml が存在しません")

    known_modules = _existing_modules(root)
    seen_ids: set[str] = set()

    for path in catalog_files:
        rel = path.relative_to(root).as_posix()
        try:
            data = _load_yaml_strict(path)
        except (OSError, yaml.YAMLError) as exc:
            errors.append(f"{rel}: YAML 読み込みエラー: {exc}")
            continue

        _check_finite_numbers(data, rel, errors)

        schema_errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
        if schema_errors:
            for err in schema_errors:
                loc = ".".join(map(str, err.absolute_path))
                errors.append(f"{rel}:{loc}: {err.message}")
            continue

        style = data["style"]
        if style != path.stem:
            errors.append(f"{rel}: style={style!r} がファイル名 {path.stem!r} と一致しません")

        for idx, idiom in enumerate(data["idioms"]):
            prefix = f"{rel}:idioms[{idx}]({idiom['id']})"
            idiom_id = idiom["id"]
            if idiom_id in seen_ids:
                errors.append(f"{prefix}: イディオム ID が重複しています")
            seen_ids.add(idiom_id)

            if not idiom_id.startswith(f"{style}."):
                errors.append(f"{prefix}: ID は '{style}.' で始まる必要があります")

            if style not in idiom["styles"]:
                errors.append(f"{prefix}: styles に所属様式 {style!r} が含まれていません")

            occupied = idiom["occupied_cells"]
            outer_bounds = occupied["bounds"]
            if not _bounds_valid(outer_bounds):
                errors.append(f"{prefix}: occupied_cells.bounds の開始座標が終了座標を超えています")
            else:
                (x1, y1, _z1), (x2, y2, _z2) = outer_bounds
                width = x2 - x1 + 1
                height = y2 - y1 + 1
                if width > idiom["min_bay_width"]:
                    errors.append(
                        f"{prefix}: 占有幅 {width} が min_bay_width={idiom['min_bay_width']} を超えています"
                    )
                if height > idiom["min_height"]:
                    errors.append(
                        f"{prefix}: 占有高さ {height} が min_height={idiom['min_height']} を超えています"
                    )

            parts = occupied["parts"]
            part_bounds_list: list[tuple[str, list[list[int]]]] = []
            for p_idx, part in enumerate(parts):
                p_bounds = part["bounds"]
                p_prefix = f"{prefix}.parts[{p_idx}]({part['role']})"
                if not _bounds_valid(p_bounds):
                    errors.append(f"{p_prefix}: bounds の開始座標が終了座標を超えています")
                    continue
                if _bounds_valid(outer_bounds) and not _bounds_within(p_bounds, outer_bounds):
                    errors.append(f"{p_prefix}: occupied_cells.bounds の範囲外です")
                for prev_role, prev_bounds in part_bounds_list:
                    if _bounds_overlap(p_bounds, prev_bounds):
                        errors.append(
                            f"{p_prefix}: 他の構成要素 ({prev_role}) と占有セルが重複しています"
                        )
                part_bounds_list.append((part["role"], p_bounds))

            fallback = idiom.get("fallback_when_narrow")
            if fallback is not None and fallback["max_bay_width"] >= idiom["min_bay_width"]:
                errors.append(
                    f"{prefix}: fallback_when_narrow.max_bay_width ({fallback['max_bay_width']}) "
                    f"は min_bay_width ({idiom['min_bay_width']}) 未満である必要があります"
                )

            for mod in idiom.get("related_modules", []):
                if mod not in known_modules:
                    errors.append(f"{prefix}: related_modules の参照先 {mod!r} が modules/ に存在しません")

    return errors


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]).resolve() if args else Path(__file__).resolve().parent.parent
    errors = validate_idiom_catalogs(root)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    idiom_files = sorted((root / "idioms").glob("*.yaml"))
    total_idioms = sum(len(_load_yaml_strict(p)["idioms"]) for p in idiom_files)
    print(f"OK: {len(idiom_files)} 様式・{total_idioms} 件の建築イディオム定義が検証を通過しました。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
