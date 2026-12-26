import capstone, json, struct, sys, io, os
ROOT=r"D:\bd2-re\official-2.41.13\x"
SO=os.path.join(ROOT,"libs","lib","arm64-v8a","libil2cpp.so")
b=open(SO,"rb").read()
# ELF program headers -> vaddr to offset
e_phoff=struct.unpack_from("<Q",b,0x20)[0]; e_phnum=struct.unpack_from("<H",b,0x38)[0]; e_phentsize=struct.unpack_from("<H",b,0x36)[0]
segs=[]
for i in range(e_phnum):
    o=e_phoff+i*e_phentsize
    p_type,p_flags=struct.unpack_from("<II",b,o)
    p_offset,p_vaddr,p_paddr,p_filesz,p_memsz=struct.unpack_from("<QQQQQ",b,o+8)
    if p_type==1: segs.append((p_offset,p_vaddr,p_filesz))
def v2o(v):
    for off,va,fsz in segs:
        if va<=v<va+fsz: return off+(v-va)
    return None
sj=json.load(open(os.path.join(ROOT,"out","script.json"),encoding="utf-8"))
addr2name={}
for m in sj.get("ScriptMethod",[]):
    addr2name.setdefault(m["Address"], m["Name"])
for m in sj.get("ScriptMetadataMethod",[]):
    addr2name.setdefault(m["Address"], m.get("Name","?"))
# also ScriptString? no
methods=sorted(addr2name.keys())
import bisect
cs=capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
def esc(s): return "".join(c if ord(c)<128 else "\\u%04X"%ord(c) for c in s)
def dis(rva, size=1600, only_calls=False, label=""):
    o=v2o(rva)
    out=[]
    out.append("==== %s @ %x ===="%(label,rva))
    count=0
    for ins in cs.disasm(b[o:o+size], rva):
        count+=1
        extra=""
        if ins.mnemonic in ("bl","b") and ins.op_str.startswith("#"):
            try:
                tgt=int(ins.op_str[1:],16)
                nm=addr2name.get(tgt)
                if nm: extra="  ; -> %s @%x"%(esc(nm)[:120],tgt)
                else:
                    # nearest symbol below?
                    idx=bisect.bisect_right(methods,tgt)-1
                    if idx>=0 and tgt-methods[idx]<0x80:
                        extra="  ; ~ %s+0x%x"%(esc(addr2name[methods[idx]])[:100],tgt-methods[idx])
            except: pass
        if only_calls and not extra and ins.mnemonic not in ("ret",): continue
        out.append("%08x: %-7s %-30s%s"%(ins.address,ins.mnemonic,ins.op_str,extra))
        if ins.mnemonic=="ret" and count>3: break
    return "\n".join(out)
if __name__=="__main__":
    rva=int(sys.argv[1],16); size=int(sys.argv[2]) if len(sys.argv)>2 else 1600
    only = len(sys.argv)>3 and sys.argv[3]=="calls"
    print(dis(rva,size,only,sys.argv[4] if len(sys.argv)>4 else ""))
