// ELF helper + inspect special anchors
const fs = require("fs");
function loadElf(path) {
  const buf = fs.readFileSync(path);
  const phoff = Number(buf.readBigUInt64LE(0x20));
  const phentsize = buf.readUInt16LE(0x36);
  const phnum = buf.readUInt16LE(0x38);
  const segs = [];
  for (let i = 0; i < phnum; i++) {
    const o = phoff + i * phentsize;
    const type = buf.readUInt32LE(o);
    if (type !== 1) continue;
    segs.push({ off: Number(buf.readBigUInt64LE(o + 8)), vaddr: Number(buf.readBigUInt64LE(o + 16)), filesz: Number(buf.readBigUInt64LE(o + 32)), memsz: Number(buf.readBigUInt64LE(o + 40)) });
  }
  return { buf, segs };
}
function readAt(elf, vaddr, len) {
  for (const s of elf.segs) if (vaddr >= s.vaddr && vaddr < s.vaddr + s.filesz) { const o = s.off + (vaddr - s.vaddr); return elf.buf.subarray(o, o + len); }
  return null;
}
module.exports = { loadElf, readAt };
if (require.main === module) {
  const e12 = loadElf("D:/bd2-re/apk/x/lib/arm64-v8a/libil2cpp.so");
  const e13 = loadElf("D:/bd2-re/official-2.41.13/x/libs/lib/arm64-v8a/libil2cpp.so");
  console.log("12 segs:", JSON.stringify(e12.segs));
  console.log("13 segs:", JSON.stringify(e13.segs));
  const t12 = JSON.parse(fs.readFileSync("D:/bd2-re/apk/x/out/dump.json", "utf8"));
  const t13 = JSON.parse(fs.readFileSync("D:/bd2-re/official-2.41.13/x/out/dump.json", "utf8"));
  const find12 = (rva) => { let best = null; for (const t of t12) for (const m of t.methods) if (m.rva != null && m.rva <= rva && (!best || m.rva > best.m.rva)) best = { t, m }; return best; };
  console.log("12 @114453420:", JSON.stringify(find12(114453420).t.name), find12(114453420).m.rva, JSON.stringify(find12(114453420).m.name), "bytes", readAt(e12, 114453420, 32).toString("hex"));
  console.log("12 @79341796:", JSON.stringify(find12(79341796).t.name), find12(79341796).m.rva, JSON.stringify(find12(79341796).m.name));
  // methods in network_range
  const inR = [];
  for (const t of t12) for (const m of t.methods) if (m.rva != null && m.rva >= 79297240 && m.rva < 79345680) inR.push([m.rva, t.name, m.name, m.params.length]);
  inR.sort((a, b) => a[0] - b[0]);
  for (const x of inR) console.log("  ", x[0], "=>", x[3], JSON.stringify(x[1]), JSON.stringify(x[2]), x[0] - 79297240);
  console.log("12 @79341796 bytes:", readAt(e12, 79341780, 40).toString("hex"));
}
