#!/usr/bin/env python3
"""Versao 2 (tambem abre os blocos compactados "segs"). Inventario dos shaders de PS4 dentro da pasta do Detroit (CUSA08344).

So LE os arquivos do jogo; nunca escreve neles. Precisa apenas do Python 3.8+.

Uso:  python extrair_shaders_detroit.py "D:\\Detroit\\CUSA08344"

Cria, na pasta de onde voce rodar, "shaders_detroit" com:
  inventario.json       contagens por arquivo, tipo de shader e tipo de recurso
  shaders_NNN.zip       shaders unicos, em partes pequenas
"""
import collections, concurrent.futures, hashlib, json, mmap, os, pathlib, struct, sys, time, zipfile, zlib

MARK = b"OrbShdr"
TOKEN = b"\xff\x03\xeb\xbe"          # primeira instrucao de um shader de PS4
MAX_SHADER = 1 << 20
PART_LIMIT = 8 * 1024 * 1024
STAGES = {0: "ps", 1: "vs", 2: "es", 3: "ls", 4: "cs", 5: "gs", 6: "vs_copy", 7: "hs", 8: "ds"}


def shader_at(data, mark):
    """(inicio, fim, info) do shader cujo rodape comeca em mark, ou None."""
    if mark + 28 > len(data):
        return None
    word, = struct.unpack_from("<I", data, mark + 8)
    crypt, crc = struct.unpack_from("<QI", data, mark + 16)
    low = max(0, mark - MAX_SHADER)
    at = data.rfind(TOKEN, low, mark)
    while at >= 0:
        # a 2a palavra diz onde esta o rodape: (imm + 1) * 2 palavras apos o inicio
        if (struct.unpack_from("<I", data, at + 4)[0] + 1) * 8 == mark - at:
            return at, mark + 28, {"stage": word >> 2 & 15, "length": word >> 8,
                                   "hash": "%016x" % crypt, "crc": "%08x" % crc}
        at = data.rfind(TOKEN, low, at)
    return None


SEGS = b"segs"


def unpack_segs(data, at):
    """Conteudo de um bloco "segs" (pedacos deflate de ate 64 KB), ou None se nao for um."""
    if at + 16 > len(data):
        return None
    version, count, full, packed = struct.unpack_from("<HHII", data, at + 4)
    if version != 1 or not count or (full + 0xffff) >> 16 != count or at + packed > len(data):
        return None
    out = []
    for i in range(count):
        zsize, size, off = struct.unpack_from("<HHI", data, at + 16 + 8 * i)
        zsize, size, start = zsize or 65536, size or 65536, at + (off & ~1)
        raw = data[start:start + zsize]
        if off & 1:
            raw = zlib.decompressobj(-15).decompress(raw)
        if len(raw) != size:
            raise ValueError("pedaco com tamanho errado")
        out.append(raw)
    whole = b"".join(out)
    if len(whole) != full:
        raise ValueError("bloco com tamanho errado")
    return whole


def shaders_in(whole):
    """(marcas, [(info, bytes)]) de um bloco ja descompactado."""
    marks, found, at = 0, [], whole.find(MARK)
    while at >= 0:
        marks += 1
        hit = shader_at(whole, at)
        if hit:
            found.append((hit[2], whole[hit[0]:hit[1]]))
        at = whole.find(MARK, at + 1)
    return marks, found


def scan_segs(data, at):
    whole = unpack_segs(data, at)
    return None if whole is None else shaders_in(whole)


def read_index(path):
    """Tabelas do BigFile_PS4.idm: lista de (tipo, id, posicao, tamanho, numero do arquivo)."""
    b = path.read_bytes()
    if b[:20] != b"QUANTICDREAMTABIDMEM":
        return []
    out = []
    for i in range(struct.unpack_from("<I", b, 0x18)[0]):
        kind, count, off = struct.unpack_from("<IIQ", b, 0x20 + 16 * i)
        for j in range(count):
            p = off + 1044 + 20 * j
            if p + 20 > len(b):
                break
            rid, pos, size, _, num = struct.unpack_from("<5I", b, p)
            out.append((kind, rid, pos, size, num))
    return out


def main():
    if len(sys.argv) != 2 or not pathlib.Path(sys.argv[1]).is_dir():
        sys.exit(__doc__)
    game = pathlib.Path(sys.argv[1]).resolve()
    out = pathlib.Path.cwd() / "shaders_detroit"
    if game == out.resolve() or game in out.resolve().parents:
        sys.exit("Rode o script de fora da pasta do jogo, para nada ser gravado nela.")
    out.mkdir(exist_ok=True)
    for old in out.glob("shaders_*.zip"):
        old.unlink()

    files = [p for p in sorted(game.rglob("*")) if p.is_file() and
             (p.name.lower().startswith("bigfile") or p.suffix.lower() in (".bin", ".prx", ".sprx", ".elf"))]
    if not files:
        sys.exit("Nenhum BigFile nem eboot.bin nessa pasta.")

    report = {"files": {}, "stages": collections.Counter(), "errors": []}
    seen, marks_by_file = set(), {}
    part, number = None, 0

    def keep(info, blob):
        nonlocal part, number
        digest = hashlib.sha1(blob).hexdigest()
        if digest in seen:
            return 0
        seen.add(digest)
        stage = STAGES.get(info["stage"], "tipo%d" % info["stage"])
        report["stages"][stage] += 1
        if part is None:
            number += 1
            part = zipfile.ZipFile(out / ("shaders_%03d.zip" % number), "w", zipfile.ZIP_DEFLATED)
        part.writestr("%s_%s_%s.bin" % (stage, info["hash"], digest[:8]), blob)
        if part.fp.tell() > PART_LIMIT:
            part.close()
            part = None
        return 1

    workers = max(2, os.cpu_count() or 2)
    pool = concurrent.futures.ThreadPoolExecutor(workers)
    for path in files:
        size, begin = path.stat().st_size, time.time()
        row = {"size": size, "markers": 0, "shaders": 0, "new": 0, "start_not_found": 0,
               "segs": 0, "segs_texture": 0, "segs_failed": 0, "segs_not_a_block": 0, "segs_markers": 0, "segs_shaders": 0}
        report["files"][str(path.relative_to(game))] = row
        if not size:
            continue
        positions = []
        try:
            with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
                at = data.find(MARK)
                while at >= 0:
                    row["markers"] += 1
                    positions.append(at)
                    found = shader_at(data, at)
                    if not found:
                        row["start_not_found"] += 1
                    else:
                        row["shaders"] += 1
                        row["new"] += keep(found[2], data[found[0]:found[1]])
                    at = data.find(MARK, at + 1)

                # Blocos compactados. Os de textura (ETF_RAW) nao tem shader e sao pulados.
                waiting = collections.deque()

                def finish(limit):
                    while len(waiting) > limit:
                        where, job = waiting.popleft()
                        try:
                            result = job.result()
                        except (ValueError, zlib.error, struct.error) as error:
                            row["segs_failed"] += 1
                            if len(report["errors"]) < 50:
                                report["errors"].append("%s @%d: %s" % (path.name, where, error))
                            continue
                        if result is None:
                            row["segs_not_a_block"] += 1
                            continue
                        row["segs"] += 1
                        row["segs_markers"] += result[0]
                        row["segs_shaders"] += len(result[1])
                        for info, blob in result[1]:
                            row["new"] += keep(info, blob)

                at = data.find(SEGS)
                while at >= 0:
                    if data[max(0, at - 27):max(0, at - 20)] == b"ETF_RAW":
                        row["segs_texture"] += 1
                    else:
                        waiting.append((at, pool.submit(scan_segs, data, at)))
                        finish(workers * 4)
                    at = data.find(SEGS, at + 4)
                finish(0)
        except (OSError, ValueError) as error:
            report["errors"].append("%s: %s" % (path.name, error))
        marks_by_file[path.name.lower()] = positions
        print("%-28s %6.0f MB  shaders: %6d  novos: %6d  (%.0f s)" %
              (path.name, size / 1e6, row["shaders"] + row["segs_shaders"], row["new"], time.time() - begin), flush=True)
    if part is not None:
        part.close()

    # Que tipo de recurso guarda shaders, e como comeca cada tipo (mostra se ha compressao).
    index = game / "BigFile_PS4.idm"
    kinds = {}
    if index.is_file():
        spans = collections.defaultdict(list)
        for kind, rid, pos, size, num in read_index(index):
            row = kinds.setdefault(str(kind), {"resources": 0, "bytes": 0, "with_shader": 0, "markers": 0, "samples": []})
            row["resources"] += 1
            row["bytes"] += size
            spans[num].append((pos, size, row))
        for num, items in spans.items():
            path = game / ("BigFile_PS4.dat" if num == 0 else "BigFile_PS4.d%02d" % num)
            if not path.is_file():
                report["errors"].append("indice cita um arquivo ausente: %s" % path.name)
                continue
            marks, k = marks_by_file.get(path.name.lower(), []), 0
            with path.open("rb") as handle:
                for pos, size, row in sorted(items, key=lambda item: item[:2]):
                    while k < len(marks) and marks[k] < pos:
                        k += 1
                    j = k
                    while j < len(marks) and marks[j] < pos + size:
                        j += 1
                    row["markers"] += j - k
                    row["with_shader"] += j > k
                    if len(row["samples"]) < 3:
                        handle.seek(pos)
                        row["samples"].append(handle.read(min(size, 96)).hex())
    report["resource_kinds"] = kinds
    report["unique_shaders"] = len(seen)
    (out / "inventario.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("\nShaders unicos: %d   por tipo: %s" % (len(seen), dict(report["stages"])))
    if not seen:
        print("Nenhum shader a vista: devem estar compactados. O inventario.json mostra o formato.")
    print("Resultado em:", out)


if __name__ == "__main__":
    main()
