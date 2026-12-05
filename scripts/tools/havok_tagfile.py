"""Metadata-driven Havok 2018 tagfile inspection; never guesses data offsets.

Format reference: HKLib (MIT), The12thAvenger, hk2018/Binary serializer.
The original TYPE/ITEM/PTCH tables are retained for size-preserving edits.

Canonical cross-asset home, promoted from a validated building-native-damage
chain. New assets must import from here:

    sys.path.insert(0, str(ROOT / 'scripts/tools'))
    from havok_tagfile import Tagfile

CLI:
  havok_tagfile.py <file.hkt> [report.json]   full report (original behavior)
  havok_tagfile.py <file.hkt> --selftest      parse and print a JSON summary;
                                              exit 0 on success, 1 on failure
"""
from pathlib import Path
import struct
import json
from collections import Counter


class Tagfile:
    def __init__(self, path):
        self.path = Path(path)
        self.data = bytearray(self.path.read_bytes())
        self.sections = {}
        def walk(start, end):
            while start < end:
                size = struct.unpack_from('>I', self.data, start)[0] & 0x0fffffff
                name = self.data[start+4:start+8].decode('ascii')
                assert 8 <= size <= end-start, (start, size, end)
                self.sections[name] = (start+8, start+size)
                if name in ('TAG0', 'TYPE', 'INDX'):
                    walk(start+8, start+size)
                start += size
        walk(0, len(self.data))
        self.base = self.sections['DATA'][0]
        self.types = [dict(name='NULL', size=0, fields=[], parent=0, format=0)]
        strings = self.chunk('TSTR').decode('ascii').split('\0')
        names = self.chunk('FSTR').decode('ascii').split('\0')
        self.cursor = self.sections['TNA1'][0]
        n = self.varint()
        for i in range(1, n):
            name = strings[self.varint()]
            params = [(strings[self.varint()], self.varint()) for _ in range(self.varint())]
            self.types.append(dict(name=name, params=params, fields=[], parent=0))
        self.cursor = self.sections['TBDY'][0]
        self.tbdy_order = []
        tbdy_end = self.sections['TBDY'][1]
        while self.cursor < tbdy_end:
            idx = self.varint()
            if not idx:
                break
            self.tbdy_order.append(idx)
            t = self.types[idx]
            t['parent'] = self.varint()
            opt = t['optional'] = self.varint()
            for flag, field in ((1,'format'), (2,'subtype'), (4,'version')):
                if opt & flag:
                    t[field] = self.varint()
            if opt & 8:
                t['size'], t['alignment'] = self.varint(), self.varint()
            if opt & 16:
                t['flags'] = self.varint()
            if opt & 32:
                count = self.varint()
                t['field_count_raw'] = count
                for _ in range(count & 65535):
                    t['fields'].append(dict(name=names[self.varint()], flags=self.varint(), offset=self.varint(), type=self.varint()))
            if opt & 64:
                t['interfaces'] = [(self.varint(), self.varint()) for _ in range(self.varint())]
            assert not opt & 128, 'Unsupported attributes'
        assert not any(self.data[self.cursor:self.sections['TBDY'][1]])
        for i in range(1, n):
            for key in ('size', 'format', 'subtype'):
                self.inherited(i, key)
        self.items = []
        begin, end = self.sections['ITEM']
        assert (end-begin) % 12 == 0
        for off in range(begin, end, 12):
            typ, pos, count = struct.unpack_from('<III', self.data, off)
            self.items.append(dict(type=typ & 0xffffff, kind=typ >> 28, offset=self.base+pos, count=count))

    def inherited(self, i, key):
        t = self.types[i]
        if key not in t:
            t[key] = self.inherited(t['parent'], key) if t['parent'] else 0
        return t[key]

    def chunk(self, name):
        a,b = self.sections[name]
        return self.data[a:b]

    def varint(self):
        prefix = self.data[self.cursor]
        for bits,n,mask in ((7,1,0),(14,2,128),(21,3,192),(27,4,224),(35,5,232),(40,6,248),(59,8,240),(64,9,249)):
            if prefix & (255 ^ ((1 << (bits % 8))-1)) == mask:
                v = int.from_bytes(self.data[self.cursor:self.cursor+n], 'big') & ((1 << bits)-1)
                self.cursor += n
                return v
        raise ValueError(prefix)

    def fields(self, i):
        t = self.types[i]
        return (self.fields(t['parent']) if t['parent'] else []) + t['fields']

    def field(self, item, name, element=0):
        it = self.items[item]
        f = next(f for f in self.fields(it['type']) if f['name'] == name)
        return it['offset'] + element * self.types[it['type']]['size'] + f['offset'], f['type']

    def scalar(self, offset, typ):
        t = self.types[typ]
        kind = t['format'] & 15
        size = t['size']
        if kind in (3,6):
            return {'ref': int.from_bytes(self.data[offset:offset+size], 'little')}
        if kind == 4 or kind == 2:
            return int.from_bytes(self.data[offset:offset+size], 'little', signed=bool(t['format'] & 512))
        if kind == 5:
            if size == 2 and t['name'] == 'hkHalf16':
                return struct.unpack('<f',b'\0\0'+self.data[offset:offset+2])[0]
            return struct.unpack_from({2:'<e',4:'<f',8:'<d'}[size], self.data, offset)[0]
        if kind == 8:
            if t['name'] in ('hkArray','hkRelArray'):
                return {'ref': struct.unpack_from('<I' if size == 4 else '<Q',self.data,offset)[0]}
            sub = t['subtype']; unit = self.types[sub]['size']
            if not unit:
                return {'raw': self.data[offset:offset+size].hex(), 'type':t['name']}
            return [self.scalar(offset+j*unit,sub) for j in range(size//unit)]
        if kind == 7:
            return {f['name']: self.scalar(offset+f['offset'],f['type']) for f in self.fields(typ)}
        return {'raw': self.data[offset:offset+size].hex(), 'type':t['name']}

    def get(self, item, element=0):
        it = self.items[item]
        return self.scalar(it['offset'] + element*self.types[it['type']]['size'], it['type'])

    def string(self, item):
        if not item:
            return ''
        it = self.items[item]
        return bytes(self.data[it['offset']:it['offset']+it['count']]).split(b'\0')[0].decode('utf-8')

    def report(self):
        counts = Counter()
        for it in self.items[1:]:
            counts[self.types[it['type']]['name']] += it['count']
        return dict(source=str(self.path), sections=self.sections, types=self.types, items=self.items, counts=counts)


if __name__ == '__main__':
    import argparse
    import sys
    parser = argparse.ArgumentParser(description='Havok 2018 tagfile inspector (metadata-driven; never guesses offsets).')
    parser.add_argument('hkt')
    parser.add_argument('report', nargs='?', help='write full JSON report here (original behavior)')
    parser.add_argument('--selftest', action='store_true', help='parse and print a JSON summary; exit 1 on failure')
    args = parser.parse_args()
    try:
        h = Tagfile(args.hkt)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'ok': False, 'source': args.hkt, 'error': str(exc)}))
        sys.exit(1)
    if args.selftest:
        counts = h.report()['counts']
        rigid = sum(v for k, v in counts.items() if 'RigidBody' in k)
        print(json.dumps({
            'ok': True,
            'source': str(h.path),
            'sections': sorted(h.sections),
            'type_count': len(h.types) - 1,
            'item_count': len(h.items) - 1,
            'rigid_body_items': rigid,
        }, indent=2))
        sys.exit(0)
    if args.report:
        Path(args.report).write_text(json.dumps(h.report(), indent=2), encoding='utf-8')
    print(json.dumps(h.report()['counts'], indent=2))
