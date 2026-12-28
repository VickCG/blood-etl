"""Optional YAML authoring tool. Pipe stdout to a new JSON plan file."""
import json
import sys

import yaml


class StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        event = self.peek_event()
        if event.anchor or event.tag:
            raise ValueError
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = {}
        for key, value in node.value:
            name = self.construct_object(key, deep=True)
            if not isinstance(name, str) or name in result:
                raise ValueError
            result[name] = self.construct_object(value, deep=True)
        return result


def compile_plan(data):
    if len(data) > 16384:
        raise ValueError
    value = yaml.load(data.decode("utf-8"), Loader=StrictLoader)
    if not isinstance(value, dict):
        raise ValueError
    encoded = json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode()) >= 16384:
        raise ValueError
    return encoded


if __name__ == "__main__":
    try:
        print(compile_plan(sys.stdin.buffer.read(16385)))
    except (ValueError, TypeError, RecursionError, yaml.YAMLError):
        print("E_YAML: invalid, oversized or unsupported YAML plan", file=sys.stderr)
        sys.exit(2)
