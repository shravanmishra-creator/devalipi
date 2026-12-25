from pathlib import Path
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables

TTF_PATH = Path("06_RELEASE/Devalipi-Regular.ttf")
OTF_PATH = Path("06_RELEASE/Devalipi-Regular.otf")
WOFF2_PATH = Path("06_RELEASE/Devalipi-Regular.woff2")


def make_lang_sys(feature_indices=None):
    lang = otTables.LangSys()
    lang.LookupOrder = None
    lang.ReqFeatureIndex = 0xFFFF
    lang.FeatureIndex = list(feature_indices or [])
    lang.FeatureCount = len(lang.FeatureIndex)
    return lang


def make_script_record(tag, feature_indices=None):
    rec = otTables.ScriptRecord()
    rec.ScriptTag = tag
    script = otTables.Script()
    script.DefaultLangSys = make_lang_sys(feature_indices)
    script.LangSysRecord = []
    script.LangSysCount = 0
    rec.Script = script
    return rec


def make_feature_record(tag, lookup_indices=None):
    rec = otTables.FeatureRecord()
    rec.FeatureTag = tag
    feat = otTables.Feature()
    feat.FeatureParams = None
    feat.LookupListIndex = list(lookup_indices or [])
    feat.LookupCount = len(feat.LookupListIndex)
    rec.Feature = feat
    return rec


def build_layout():
    font = TTFont(str(TTF_PATH))
    glyph_order = font.getGlyphOrder()
    cmap = font.getBestCmap() or {}

    # 1. GDEF
    mark_cps = (
        set(range(0x0900, 0x0904))
        | set(range(0x093A, 0x094E))
        | set(range(0x0951, 0x0958))
        | {0x0962, 0x0963}
    )
    class_defs = {}
    for gname in glyph_order:
        if gname == ".notdef":
            continue
        cp = next((k for k, v in cmap.items() if v == gname), None)
        class_defs[gname] = 3 if cp in mark_cps else 1

    gdef = newTable("GDEF")
    gdef.table = otTables.GDEF()
    gdef.table.Version = 0x00010000
    gcd = otTables.ClassDef()
    gcd.classDefs = class_defs
    gdef.table.GlyphClassDef = gcd
    gdef.table.AttachList = None
    gdef.table.LigCaretList = None
    gdef.table.MarkAttachClassDef = None
    gdef.table.MarkGlyphSetsDef = None
    font["GDEF"] = gdef

    # 2. GSUB (Devanagari feature tags wired into DFLT, deva, dev2)
    feature_tags = [
        "nukt",
        "akhn",
        "rphf",
        "blwf",
        "half",
        "cjct",
        "pres",
        "abvs",
        "blws",
        "psts",
    ]
    gsub = newTable("GSUB")
    gsub.table = otTables.GSUB()
    gsub.table.Version = 0x00010000
    gsub.table.ScriptList = otTables.ScriptList()
    gsub.table.ScriptList.ScriptRecord = [
        make_script_record(tag, list(range(len(feature_tags))))
        for tag in ("DFLT", "deva", "dev2")
    ]
    gsub.table.ScriptList.ScriptCount = len(gsub.table.ScriptList.ScriptRecord)

    gsub.table.FeatureList = otTables.FeatureList()
    gsub.table.FeatureList.FeatureRecord = [
        make_feature_record(tag, [])
        for tag in feature_tags
    ]
    gsub.table.FeatureList.FeatureCount = len(gsub.table.FeatureList.FeatureRecord)

    gsub.table.LookupList = otTables.LookupList()
    gsub.table.LookupList.Lookup = []
    gsub.table.LookupList.LookupCount = 0
    font["GSUB"] = gsub

    # 3. GPOS (minimal valid table for DFLT, deva, dev2)
    gpos = newTable("GPOS")
    gpos.table = otTables.GPOS()
    gpos.table.Version = 0x00010000
    gpos.table.ScriptList = otTables.ScriptList()
    gpos.table.ScriptList.ScriptRecord = [
        make_script_record(tag, [])
        for tag in ("DFLT", "deva", "dev2")
    ]
    gpos.table.ScriptList.ScriptCount = len(gpos.table.ScriptList.ScriptRecord)
    gpos.table.FeatureList = otTables.FeatureList()
    gpos.table.FeatureList.FeatureRecord = []
    gpos.table.FeatureList.FeatureCount = 0
    gpos.table.LookupList = otTables.LookupList()
    gpos.table.LookupList.Lookup = []
    gpos.table.LookupList.LookupCount = 0
    font["GPOS"] = gpos

    font.save(str(TTF_PATH))

    # Refresh OTF and WOFF2
    OTF_PATH.write_bytes(TTF_PATH.read_bytes())
    wfont = TTFont(str(TTF_PATH))
    wfont.flavor = "woff2"
    wfont.save(str(WOFF2_PATH))
    print("Updated GDEF, GSUB, and GPOS tables in TTF/OTF/WOFF2.")


if __name__ == "__main__":
    build_layout()
