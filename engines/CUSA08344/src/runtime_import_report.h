/* Runtime import provenance. Records actual relocation outcomes, not API support. */
#ifndef DETROIT_RUNTIME_IMPORT_REPORT_H
#define DETROIT_RUNTIME_IMPORT_REPORT_H
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#endif

typedef enum {
    IMPORT_RESOLVED_RUNTIME, IMPORT_RESOLVED_NATIVE, IMPORT_EXPLICIT_STUB,
    IMPORT_UNRESOLVED, IMPORT_STATUS_COUNT
} ImportStatus;
static const char *const import_status_names[IMPORT_STATUS_COUNT]={
    "resolved_runtime","resolved_native","explicit_stub","unresolved"
};
/* The loader caps relocations at one million and imports at 100,000. */
typedef struct { uint32_t count[IMPORT_STATUS_COUNT]; } ImportReportRow;

static void import_report_note(ImportReportRow *rows,uint64_t index,uint64_t kind,ImportStatus status) {
    if (rows) ++rows[index*2+kind-1].count[status];
}

/* Scoped NIDs are normally ASCII. Escape arbitrary input bytes as JSON
 * Unicode code points so even invalid UTF-8 cannot corrupt the report. */
static void import_report_string(FILE *out,const char *s) {
    fputc('"',out);
    for (const unsigned char *p=(const unsigned char *)s; *p; ++p) {
        if (*p=='"' || *p=='\\') { fputc('\\',out); fputc(*p,out); }
        else if (*p<0x20 || *p>=0x80) fprintf(out,"\\u%04x",(unsigned)*p);
        else fputc(*p,out);
    }
    fputc('"',out);
}

static int import_report_publish(const char *directory,char (*names)[128],uint64_t count,
                                 const ImportReportRow *rows,int strict_imports) {
    if (!rows) return -1;
    const char *suffix="/imports-report.json";
    size_t n=strlen(directory);
    if (n>SIZE_MAX-strlen(suffix)-5) return -1;
    char *path=malloc(n+strlen(suffix)+1), *temp=malloc(n+strlen(suffix)+5);
    if (!path || !temp) { free(path); free(temp); return -1; }
    sprintf(path,"%s%s",directory,suffix);
    sprintf(temp,"%s.tmp",path);
    FILE *out=fopen(temp,"wb");
    if (!out) { free(path); free(temp); return -1; }

    uint64_t totals[IMPORT_STATUS_COUNT]={0}, unreferenced=0;
    for (uint64_t i=0;i<count;++i) {
        int referenced=0;
        for (unsigned kind=0;kind<2;++kind)
            for (unsigned s=0;s<IMPORT_STATUS_COUNT;++s)
                if (rows[i*2+kind].count[s]) { ++totals[s]; referenced=1; }
        if (!referenced) ++unreferenced;
    }
    fprintf(out,"{\n  \"schema_version\":1,\n  \"strict_imports\":%s,\n"
                "  \"declared_imports\":%" PRIu64 ",\n  \"unreferenced_imports\":%" PRIu64 ",\n"
                "  \"stub_annotation_scope\":\"explicit Detroit and selected offline services; other resolved addresses are not behavioral validation\",\n"
                "  \"counts\":{",strict_imports?"true":"false",count,unreferenced);
    for (unsigned s=0;s<IMPORT_STATUS_COUNT;++s)
        fprintf(out,"%s\"%s\":%" PRIu64,s?",":"",import_status_names[s],totals[s]);
    fputs("},\n  \"imports\":[",out);
    int first=1;
    for (uint64_t i=0;i<count;++i)
        for (unsigned kind=0;kind<2;++kind)
            for (unsigned s=0;s<IMPORT_STATUS_COUNT;++s) {
                uint32_t relocations=rows[i*2+kind].count[s];
                if (!relocations) continue;
                fprintf(out,"%s\n    {\"index\":%" PRIu64 ",\"nid\":",first?"":",",i);
                first=0;
                import_report_string(out,names[i]);
                fputs(",\"symbol\":",out);
                import_report_string(out,runtime_import_name(names[i]));
                fprintf(out,",\"kind\":\"%s\",\"status\":\"%s\",\"relocations\":%" PRIu32 "}",
                        kind?"data":"function",import_status_names[s],relocations);
            }
    fputs("\n  ]\n}\n",out);
    int failed=ferror(out);
    if (fclose(out)) failed=1;
    if (!failed) {
#ifdef _WIN32
        if (!MoveFileExA(temp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)) failed=1;
#else
        if (rename(temp,path)) failed=1;
#endif
    }
    if (failed) remove(temp);
    else printf("Runtime: imports report written to %s (runtime=%" PRIu64 ", native=%" PRIu64
                ", explicit stubs=%" PRIu64 ", unresolved=%" PRIu64 ")\n",path,
                totals[IMPORT_RESOLVED_RUNTIME],totals[IMPORT_RESOLVED_NATIVE],
                totals[IMPORT_EXPLICIT_STUB],totals[IMPORT_UNRESOLVED]);
    free(path); free(temp);
    return failed?-1:0;
}
#endif
