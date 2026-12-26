"""Check pinned files and exact references without changing source or output files."""
import argparse
import hashlib
import json
import re
from pathlib import Path


def resolve_pointer(value, pointer):
    if not isinstance(pointer, str) or (pointer and not pointer.startswith('/')):
        raise ValueError('JSON pointer must be empty or start with /')
    for token in pointer.split('/')[1:]:
        if re.search(r'~(?![01])', token):
            raise ValueError('Invalid JSON pointer escape')
        token = token.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            if not re.fullmatch(r'0|[1-9][0-9]*', token):
                raise ValueError('Array reference needs a nonnegative canonical index')
            value = value[int(token)]
        elif isinstance(value, dict):
            value = value[token]
        else:
            raise ValueError('Pointer traverses a scalar')
    return value


def _artifact_path(base, value):
    if not isinstance(value, str) or not value:
        raise ValueError('Artifact path is empty or not text')
    return (base / value).resolve()


def _decode_source(path, content):
    try:
        text = content.decode('utf-8')
    except UnicodeDecodeError:
        return content
    return json.loads(text) if path.suffix == '.json' else text


def _load_pin(base, pin, sources):
    path = _artifact_path(base, pin['path'])
    if path in sources:
        raise ValueError('Duplicate source: ' + str(path))
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != pin['sha256']:
        raise ValueError('Source hash changed: ' + str(path))
    sources[path] = _decode_source(path, content)


def _load_inputs(manifest_path, evidence_path):
    base = manifest_path.resolve().parent
    manifest = json.loads(manifest_path.read_text())
    evidence = json.loads(evidence_path.read_text())
    pins, references = manifest['sources'], evidence['references']
    if not isinstance(pins, list) or not pins or not isinstance(references, list) or not references:
        raise ValueError('Nonempty sources and references arrays are required')
    sources = {}
    for pin in pins:
        _load_pin(base, pin, sources)
    return base, sources, references


def _verify_reference(base, sources, reference):
    path = _artifact_path(base, reference['artifact'])
    if path not in sources:
        raise ValueError('Referenced artifact has no source pin: ' + str(path))
    if isinstance(sources[path], bytes):
        raise ValueError('Binary source needs a pinned text extraction for exact references')
    value = resolve_pointer(sources[path], reference['pointer'])
    if 'expected' in reference and json.dumps(value, sort_keys=True) != json.dumps(reference['expected'], sort_keys=True):
        raise ValueError('Referenced value differs from expected source value')
    if 'quote' in reference:
        quote = reference['quote']
        if not isinstance(quote, str) or not quote or not isinstance(value, str) or quote not in value:
            raise ValueError('Quoted text is absent from the referenced text')


def check(manifest_path, evidence_path):
    try:
        base, sources, references = _load_inputs(manifest_path, evidence_path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return {'status': 'BLOCKED', 'errors': [str(error)], 'meaning': 'Source evidence unavailable or inconsistent'}
    errors = []
    for index, reference in enumerate(references):
        try:
            _verify_reference(base, sources, reference)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            owner = reference.get('owner') if isinstance(reference, dict) else None
            errors.append({'reference': index, 'owner': owner, 'problem': str(error)})
    return {'status': 'ISSUES' if errors else 'PASS', 'sources': len(sources),
            'references': len(references), 'errors': errors,
            'meaning': 'Source integrity only, not semantic approval or runtime verification'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('evidence', type=Path)
    args = parser.parse_args()
    result = check(args.manifest, args.evidence)
    print(json.dumps(result, indent=2))
    return {'PASS': 0, 'ISSUES': 1, 'BLOCKED': 2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
