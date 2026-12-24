// SPDX-License-Identifier: GPL-2.0-or-later
// Runs guest shaders extracted from the game (extract_shaders.py) through the production translator, one
// process per shader. User data points at zeroed memory, so descriptors are null: this checks that shaders
// translate to valid SPIR-V, not that they draw correctly. See run.sh.
#include <cstdio>
#include <cstdlib>
#include <csignal>
#include <filesystem>
#include <fstream>
#include <vector>
#include <unistd.h>
#include <sys/wait.h>
#include <sys/mman.h>
#include "common/object_pool.h"
#include "shader_recompiler/frontend/control_flow_graph.h"
#include "shader_recompiler/frontend/decode.h"
#include "shader_recompiler/ir/program.h"
#include "shader_recompiler/profile.h"
#include "shader_recompiler/recompiler.h"
#include "shader_recompiler/backend/spirv/emit_spirv.h"
static int out = 1;
static void say(std::string s) { for (auto& c : s) if (c=='\n'||c=='\t') c=' '; s += '\n'; (void)!write(out, s.data(), s.size()); }
void assert_fail_impl() { say("ASSERT"); _exit(3); }
void unreachable_impl() { say("UNREACHABLE"); _exit(4); }
namespace Common::Log {
bool ShouldLog(Level l) { return true; }
void Write(std::string_view, Level l, const char* f, int line, const char*, std::string&& m) {
    if (int(l) >= 3) { std::string s(f); s = s.substr(s.rfind('/')+1); say("LOG"+std::to_string(int(l))+" "+s+":"+std::to_string(line)+" "+m); }
}
}
namespace Shader { void EmitControlFlowGraph(IR::Program&, Pools&, Gcn::CFG&, RuntimeInfo&, const Profile&); }
using namespace Shader;
#include <dlfcn.h>
#include <ucontext.h>
#include <Zydis/Zydis.h>
static void segv(int, siginfo_t*, void* c){ auto* g=((ucontext_t*)c)->uc_mcontext.gregs; ZydisDecoder d; ZydisDecoderInit(&d,ZYDIS_MACHINE_MODE_LONG_64,ZYDIS_STACK_WIDTH_64);
 ZydisDecodedInstruction in; ZydisDecodedOperand op[10]; Dl_info di;
 if(!dladdr((void*)g[REG_RIP],&di) && ZYAN_SUCCESS(ZydisDecoderDecodeFull(&d,(void*)g[REG_RIP],15,&in,op)) && in.mnemonic==ZYDIS_MNEMONIC_MOV && op[1].type==ZYDIS_OPERAND_TYPE_MEMORY){
  if(op[0].reg.value==ZYDIS_REGISTER_RDI) g[REG_RDI]=0; else if(op[0].reg.value==ZYDIS_REGISTER_R10D) g[REG_R10]=0; else { say("SEGV other reg"); _exit(9);} g[REG_RIP]+=in.length; return; }
 say(std::string("SEGV native ")+(di.dli_sname?di.dli_sname:"?")); _exit(9);}
int main(int argc, char** argv) {
    const bool full = argv[1][0]=='f';
    std::vector<std::filesystem::path> files;
    for (auto& e : std::filesystem::directory_iterator(argv[2])) files.push_back(e.path());
    std::sort(files.begin(), files.end());
    for (auto& p : files) {
        int fd[2]; (void)!pipe(fd);
        pid_t pid = fork();
        if (!pid) {
            close(fd[0]); out = fd[1]; alarm(30); {struct sigaction sa{}; sa.sa_sigaction=segv; sa.sa_flags=SA_SIGINFO|SA_NODEFER; sigaction(SIGSEGV,&sa,0);}
            std::ifstream f(p, std::ios::binary); std::vector<char> b((std::istreambuf_iterator<char>(f)), {});
            u32 w; memcpy(&w, b.data()+b.size()-28+8, 4);
            std::vector<u32> code((w>>8)/4); memcpy(code.data(), b.data(), code.size()*4);
            const auto n = p.filename().string();
            HwStage hs = n[0]=='p'?HwStage::Fragment:n[0]=='c'?HwStage::Compute:HwStage::Vertex;
            SwStage ss = n[0]=='p'?SwStage::Fragment:n[0]=='c'?SwStage::Compute:SwStage::Vertex;
            static u32 ud[16]{};
            // one low page of guest-like memory: every user-data pointer leads to zeros, and to a fetch shader that only returns
            u32* mem = (u32*)mmap((void*)0x10000000, 1<<20, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED, -1, 0);
            mem[0] = 0xBE802000; // s_setpc_b64 s[0:1]
            for (int i=0;i<16;i+=2) ud[i]=0x10000000;
            Info info{}; info.hw_stage=hs; info.sw_stage=ss; info.user_data=ud; info.pgm_base=(VAddr)code.data();
            alignas(RuntimeInfo) static char rb[sizeof(RuntimeInfo)]; RuntimeInfo& rt=*reinterpret_cast<RuntimeInfo*>(rb); rt.Initialize(hs, ss); rt.props.num_user_data=16; rt.props.num_input_vgprs=3; rt.props.num_allocated_vgprs=256;
            if (hs==HwStage::Fragment) { rt.hw.fs.num_inputs=32; for (int i=0;i<32;i++) rt.hw.fs.inputs[i].param_index=i;
                { u32 fl=0x302; memcpy(&rt.hw.fs.en_flags,&fl,4); memcpy(&rt.hw.fs.addr_flags,&fl,4); } 
                int mi=0; for (auto& c: rt.hw.fs.color_buffers) { const int fm=getenv("FMT32")?atoi(getenv("FMT32")):0; c.data_format=AmdGpu::DataFormat::Format16_16_16_16; c.num_format=AmdGpu::NumberFormat::Float; c.export_format=(fm>>mi++&1)?AmdGpu::ShaderExportFormat::ABGR_32:AmdGpu::ShaderExportFormat::ABGR_FP16; c.swizzle=AmdGpu::IdentityMapping; }
                rt.hw.fs.z_export_format=AmdGpu::ShaderExportFormat::R_32; }
            if (hs==HwStage::Compute) { rt.hw.cs.shared_memory_size=32768; rt.hw.cs.workgroup_size={8,8,1}; rt.hw.cs.tgid_enable={true,true,true}; }
            if (hs==HwStage::Vertex) rt.hw.vs.num_outputs=0;
            Profile pr{}; pr.max_viewport_width=pr.max_viewport_height=16384; pr.max_shared_memory_size=32768; pr.supported_spirv=0x10600; pr.subgroup_size=32; pr.sparse_page_shift=16;
            pr.support_int8=pr.support_int16=pr.support_storage16=pr.support_int64=pr.support_float16=true; pr.support_float64=true;
            pr.needs_lds_barriers=pr.needs_buffer_offsets=true; pr.supports_buffer_int64_atomics=true; pr.supports_demote_to_helper=true; pr.needs_typed_storage_images=true;
            Pools pools;
            try {
                if (!full) {
                    Gcn::GcnCodeSlice sl(code.data(), code.data()+code.size()); Gcn::GcnDecodeContext d;
                    IR::Program pg{info}; while(!sl.atEnd()) pg.ins_list.emplace_back(d.decodeInstruction(sl));
                    Common::ObjectPool<Gcn::Block> bp{64}; Gcn::CFG cfg{bp, pg.ins_list};
                    EmitControlFlowGraph(pg, pools, cfg, rt, pr);
                } else {
                    auto ir = TranslateProgram(code, pools, info, rt, pr);
                    say("TRANSLATED"); Backend::Bindings bn{}; auto spv = Backend::SPIRV::EmitSPIRV(pr, rt, ir, bn);
                    if (argc>3) { std::ofstream o(std::string(argv[3])+"/"+p.stem().string()+".spv", std::ios::binary); o.write((char*)spv.data(), spv.size()*4); }
                }
                say("OK"); _exit(0);
            } catch (const TranslationRejected&) { say("REJECTED"); _exit(5); }
            catch (const std::exception& e) { say(std::string("EXC ")+e.what()); _exit(6); }
        }
        close(fd[1]); std::string r; char bf[4096]; ssize_t k; while((k=read(fd[0],bf,4096))>0) r.append(bf,k); close(fd[0]);
        int st; waitpid(pid,&st,0);
        if (WIFSIGNALED(st)) r+="SIGNAL "+std::to_string(WTERMSIG(st))+"\n";
        for (auto& c:r) if(c=='\n') c='\t';
        printf("%s\t%s\n", p.stem().c_str(), r.c_str());
    }
}
#include "common/io_file.h"
#include "common/path_util.h"
namespace Common::FS { IOFile::~IOFile() {} IOFile::IOFile(const std::filesystem::path&, FileAccessMode, FileType, FileShareFlag) {} }
namespace Common { void* GetRip(void*) { return nullptr; } }
