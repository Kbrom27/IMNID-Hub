from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

if getattr(sys, "frozen", False):
    base_dir = Path(getattr(sys, "_MEIPASS", sys.executable)).resolve()
    if base_dir.is_file():
        base_dir = base_dir.parent
    candidates = [
        base_dir / "backend" / "modules" / "interop" / "Resources",
        base_dir / "_internal" / "backend" / "modules" / "interop" / "Resources",
        Path(getattr(sys, "_MEIPASS", "")).resolve() / "backend" / "modules" / "interop" / "Resources",
        Path(__file__).resolve().with_name("Resources"),
    ]
    RESOURCES_DIR = next((c for c in candidates if c.is_dir()), candidates[-1])
else:
    RESOURCES_DIR = Path(__file__).resolve().with_name("Resources")

O3_SCHEMA_ROOT = RESOURCES_DIR / "O3" / "Schemas"
O3_METADATA_PATH = RESOURCES_DIR / "O3" / "metadata_for_openmrs_3x.json"

MATERNAL_PROGRAM = "Maternal Inpatient Data/aLoraiFNkng"
NEONATAL_PROGRAM = "Neonatal Care Form/QYJKpoUeg9F"
PROGRAM_LABELS = (MATERNAL_PROGRAM, NEONATAL_PROGRAM)

SPECIAL_COLUMNS = ["org_unit", "program", "Record ID"]
CONTEXT_COLUMNS = ["visit_date"]
HEADER_SEPARATOR = " :: "
BLANK_MARKERS = {"", "none", "null", "nan", "n/a"}
STOPWORDS = {"a", "an", "at", "for", "in", "n", "of", "on", "the", "to"}

DETAIL_COLUMNS = [
    "patient_uuid",
    "patient_display",
    "patient_id",
    "org_unit",
    "Record ID",
    "program",
    "first_name",
    "family_name",
    "age",
    "gender",
    "birth_date",
    "death_date",
    "cause_of_death",
    "address1",
    "address2",
    "address3",
    "city_village",
    "state_province",
    "county_district",
    "registration_date",
    "name_in_local_language",
    "family_name_local",
    "middle_name_local",
    "caste",
    "class",
    "education_details",
    "occupation",
    "primary_contact",
    "secondary_contact",
    "fathers_husbands_name",
    "secondary_identifier",
    "land_holding_acres",
    "debt_rs",
    "distance_from_center_km",
    "urban",
    "cluster",
    "ration_card_type",
    "family_income_per_month_rs",
    "email_address",
    "payment_method",
    "cbhi_id",
    "expiry_date",
    "visit_date",
    "diagnoses",
    "lab_results",
    "orders",
    "medications",
]

DEFAULT_PROGRAM_SPECS = {
    MATERNAL_PROGRAM: {
        "mapping_path": RESOURCES_DIR / "EMR-DHIS2 Tracker Maternal Mapping.xlsx",
        "dictionary_path": RESOURCES_DIR / "MID data disctionary.xlsx",
    },
    NEONATAL_PROGRAM: {
        "mapping_path": RESOURCES_DIR / "EMR-DHIS2 Tracker Neonatal Mapping.xlsx",
        "dictionary_path": RESOURCES_DIR / "NCF data disctionary.xlsx",
    },
}

PROGRAM_SPECS: Dict[str, Dict[str, Path]] = dict(DEFAULT_PROGRAM_SPECS)

FACILITIES = (
    ('Adama Teaching Hospital', 'ADMT'),
    ('Olenchity Primary Hospital', 'OLC'),
    ('Meki Primary Hospital', 'MKP'),
    ('Batu Primary Hospital', 'BT'),
    ('Adare GH', 'ADR'),
    ('Tula Primary Hospital', 'TUL'),
    ('Karamara Primary Hospital', 'KRM'),
    ('Dubti General Hospital', 'DUB'),
    ('Axum referral hospital', 'AxRH'),
    ('Mulu Assefa Primary hospital', 'MASPH'),
    ('Boru Meda GH', 'BRM'),
    ('Debre Birhan CSH', 'DBR'),
    ('Test', 'Test'),
    ('Abiadi General hospital', 'ABD'),
    ('Abomsa Primary Hospital', 'ABM'),
    ('Addis Alem  PH', 'AAL'),
    ('Addis Zemen  PH', 'AZ'),
    ('Adet PH', 'ADT'),
    ('Adet Primary Hospital', 'ADTPH'),
    ('Adi Daero Primary Hospital', 'ADDRPH'),
    ('Adigrat general hospital', 'AGH'),
    ('Adigudom primary hospital', 'APH'),
    ('Adishu primary hospital', 'AsPH'),
    ('Adola General Hospital', 'ADLGH'),
    ('Adwa general hospital', 'AwGH'),
    ('Agaro General Hospital', 'AGR'),
    ('Alemketema General Hospital', 'ALKTGH'),
    ('Aleta Wondo PH', 'ALW'),
    ('Amaro Kele Primary Hospital', 'AMRKPH'),
    ('Amaya Primary Hospital', 'AMYPH'),
    ('Ambo  General Hospital', 'AMG'),
    ('Ambo   university   Hospital', 'AMU'),
    ('Amdework Primary Hospital', 'AMDWPH'),
    ('Ameya Primary Hospital', 'AMY'),
    ('Andabet Primary Hospital', 'ADBTPH'),
    ('Angacha Primary Hospital', 'ANGPH'),
    ('Arba Minch General Hospital', 'AMC'),
    ('Arero Primary Hospital', 'ARRPH'),
    ('Arjo Primary Hospital', 'ARJPH'),
    ('Arsi Negelle Primary Hospital', 'ARN'),
    ('Asabot Primary Hospital', 'ASB'),
    ('Asela Teaching Hospital', 'ASLT'),
    ('Ataye Primary Hospital', 'ATYPH'),
    ('Ayder referral hospital', 'ARH'),
    ('Ayekel Primary Hospital', 'AYKPH'),
    ('Ayssaita Primary Hospital', 'ASYT'),
    ('Badessa Primary Hospital', 'BDSPH'),
    ('Bako Primary Hospital', 'BKPH'),
    ('Balegazigar General Hospital', 'BLGZGH'),
    ('Bedelle General Hospital', 'BDLGH'),
    ('Bedeno Primary Hospital', 'BDN'),
    ('Belegesgar Primary Hospital', 'BLG'),
    ('Bele Primary Hospital', 'BLPH'),
    ('Bichena Primary Hospital', 'BCNPH'),
    ('Birshwa Primary Hospital', 'BRSPH'),
    ('Bisdemo General Hospital', 'BSDMGH'),
    ('Bishoftu General Hospital', 'BSFGH'),
    ('Bisidimo General Hospital', 'BSD'),
    ('Bokoji Primary Hospital', 'BKJ'),
    ('Bona GH', 'BN'),
    ('Bore Primary Hospital', 'BRPH'),
    ('Boru meda GH', 'BRM'),
    ('Bue Primary Hospital', 'BPH'),
    ('Bule Hora General Hospital', 'BLHRGH'),
    ('Burie  PH', 'BR'),
    ('Butajira GH', 'BTJ'),
    ('Chagni PH', 'CHG'),
    ('Chalenko Primary Hospital', 'CHLKPH'),
    ('Chancho General Hospital', 'CHNGH'),
    ('Chancho Primary Hospital', 'CHN'),
    ('Chiro General Hospital', 'CHR'),
    ('Chora Primary Hospital', 'CHRPH'),
    ('Ciro General Hospital', 'CRGH'),
    ('Dangela  PH', 'DNG'),
    ('Daye GH', 'DAY'),
    ('Debark General Hospital', 'DBRKGH'),
    ('Debere Markos referral hospital', 'DMK'),
    ('Debrebirhan CSH', 'DBR'),
    ('Debresina Primary Hospital', 'DSN'),
    ('Debre Tabor referral Hospital', 'DBT'),
    ('Debre Tabor referral Hospital 2', 'DBT2'),
    ('Debrwork Primary Hospital', 'DBRWPH'),
    ('Dedar General Hospital', 'DDR'),
    ('Deder General Hospital', 'DDRGH'),
    ('Dedo Primary Hospital', 'DDO'),
    ('Dejen PH', 'DJN'),
    ('Delgi Primary Hospital', 'DLGPH'),
    ('Dembia Primary Hospital', 'DMBPH'),
    ('Delomena General Hospital', 'DLMGH'),
    ('Deneba Primary Hospital', 'DNB'),
    ('Dessie CSH', 'DSE'),
    ('Dichoto Health center', 'DCHT'),
    ('Didesa Primary Hospital', 'DDSPH'),
    ('Dilla Referral Hospital', 'DLA'),
    ('Dimtu Primary Hospital', 'DMTPH'),
    ('Dodola Primary Hospital', 'DDL'),
    ('Dore Bafano Primary hospital', 'DOR'),
    ('Doyogena Primary Hospital', 'DYGPH'),
    ('Dr Ambachew Primary Hospital', 'DAMBPH'),
    ('Dr.Bogalech Memorial GH', 'DBGM'),
    ('Dr Tsegay G/her primary hospital', 'DTPH'),
    ('Durbetie  PH', 'DRB'),
    ('Ebinate Primary Hospital', 'EBNPH'),
    ('Edaga-arbi primary hospital', 'EaPH'),
    ('Endabaguna primary hospital', 'EgPH'),
    ('Ethiopia', 'ET'),
    ('Felegehiwot Referral', 'FLG'),
    ('Fenote selam  General Hospital', 'FNS'),
    ('Feresebet  PH', 'FRS'),
    ('Fiche comprehensive specialized Referral Hospital', 'FCSRH'),
    ('FINC Abiadi General Hospital', 'FABD'),
    ('FINC Adigrat General Hospital', 'FADG'),
    ('FINC Adigudem Primary Hospital', 'FADGD'),
    ('FINC  Adwa General Hospital', 'FADW'),
    ('FINC Aksum Referral Hospital', 'FAKS'),
    ('FINC Ayder Referral Hospital', 'FAYD'),
    ('FINC Fresemaetat Primary Hospital', 'FFRS'),
    ('FINC Hagereselam Primary Hospital', 'FHGS'),
    ('FINC Lemlem Karl General Hospital', 'FLKR'),
    ('FINC Mekelle General Hospital', 'FMKL'),
    ('FINC Quiha Primary Hospital', 'FQHA'),
    ('FINC St.Marry General Hospital', 'FSTM'),
    ('FINC Tigray', 'FTIG'),
    ('FINC Wukro Maray Primary Hospital', 'FWKM'),
    ('FINC Wukro Primary Hospital', 'FWKR'),
    ('Fitche General Hospital', 'FCH'),
    ('Freweyni primary hospital', 'FRW'),
    ('Galamso General Hospital', 'GLM'),
    ('Galemiso General Hospital', 'GLMSGH'),
    ('Gambo General Hospital', 'GMBGH'),
    ('Garamuleta General Hospital', 'GRMLGH'),
    ('Gara Muleta General Hospital', 'GRM'),
    ('Gazer Primary Hospital', 'GZRPH'),
    ('Gebre Tsadik shawo GH', 'GTS'),
    ('Gedeb Primary Hospital', 'GDBPH'),
    ('Gedo General Hospital', 'GD'),
    ('Gimbichu Primary Hospital', 'GMBPH'),
    ('Gimbi General Hospital', 'GIMBGH'),
    ('Ginchi Primary Hospital', 'GNC'),
    ('Ginnir General Hospital', 'GNRGH'),
    ('Gobessa Primary Hospital', 'GBS'),
    ('Gobo university Referral Hospital', 'GBURH'),
    ('Goro Primary Hospital', 'GRPH'),
    ('Guder Primary Hospital', 'GDR'),
    ('Gursum Primary Hospital', 'GRSMPH'),
    ('Habiru PH', 'HRB'),
    ('Hagereselam primary hospital', 'HsPH'),
    ('Haik PH', 'HIK'),
    ('Halaba  GH', 'HLB'),
    ('Hantate Primary Hospital', 'HNTPH'),
    ('Haramaya General Hospital', 'HRMYGH'),
    ('Haromaya General Hospital', 'HRM'),
    ('Harsis Health Center', 'HRS'),
    ('Hawassa U/CSH', 'HWS'),
    ('Hawzen primary hospital', 'HzPH'),
    ('Hirna Primary Hospital', 'HRNPH'),
    ('Holeta Primary Hospital', 'HLTPH'),
    ('Homacho Primary Hospital', 'HMCHPH'),
    ('Hula Primary Hospital', 'HLPH'),
    ('Huruta Primary Hospital', 'HRT'),
    ('Inchini Primary Hospital', 'INC'),
    ('Inchin Primary Hospital', 'INCPH'),
    ('Injibara General Hospital', 'IJB'),
    ('Jama Primary Hospital', 'JMPH'),
    ('Jawi PH', 'JW'),
    ('Jigjiga University Sultana Shake Hassen Yebere Comprehensive Specialized Hospital', 'JJU'),
    ('Jimma University Hospital', 'JMA'),
    ('Jinka General Hospital', 'JNK'),
    ('Kamba Primary Hospital', 'KMBPH'),
    ('Karamara General Hospital', 'KRM'),
    ('Karat Primary Hospital', 'KRTPH'),
    ('Kebado Primary Hospital', 'KBDPH'),
    ('Kellala Primary Hospital', 'KLLPH'),
    ('Kemessie General Hospital', 'KMSGH'),
    ('Kercha Primary Hospital', 'KRCHPH'),
    ('Kersa Primary Hospital', 'KRS'),
    ('Koa diba Primary Hospital', 'KDBPH'),
    ('Kobo PH', 'KBO'),
    ('Kuyu General Hospital', 'KYU'),
    ('Lalibela General Hospital', 'LBLGH'),
    ('Laska Primary Hospital', 'LSKPH'),
    ('Lekatit 11 Primary Hospital', 'LKTPH'),
    ('Leku General Hospital', 'LKG'),
    ('Leku PH', 'LK'),
    ('Leman Primary Hospital', 'LMN'),
    ('Lemlem Karl general hospital', 'LKGH'),
    ('Liben Primary Hospital', 'LBNPH'),
    ('Limugenat General Hospital', 'LMGGH'),
    ('Logia Health Center', 'LOG'),
    ('Loke Ada Primary Hospital', 'LKA'),
    ('Lumamie PH', 'LMM'),
    ('Magenta Health Center', 'MGNT'),
    ('Mayani General Hospital', 'MYNGH'),
    ('Medawalabu Primary Hospital', 'MDWPH'),
    ('Mega Primary Hospital', 'MGPH'),
    ('Mehale amba Primary Hospital', 'MHAMPH'),
    ('Mekaneysus Primary Hospital', 'MKYPH'),
    ('Mekanselam General Hospital', 'MKNSGH'),
    ('Mekelle General Hospital', 'MKG'),
    ('Mekoni primary hospital', 'MPH'),
    ('Meles primary hospital', 'MelPH'),
    ('Melka Oda General Hospital', 'MOD'),
    ('Merawi  PH', 'MRW'),
    ('Meressa Primary Hospital', 'MRS'),
    ('Mertolemariam Primary Hospital', 'MRTLPH'),
    ('Metema Primary Hospital', 'MTMPH'),
    ('Metukarl Referral Hospital', 'MTKRH'),
    ('Midega Tola Primary Hospital', 'MDGT'),
    ('Mille Health Center', 'MIL'),
    ('Mizan tepi teacing Hospital', 'MTP'),
    ('Mojo Primary Hospital', 'MJPH'),
    ('Moyale Primary Hospital', 'MYLPH'),
    ('Mudulla Primary Hospital', 'MDLPH'),
    ('MukaTuri Primary Hospital', 'MKTRPH'),
    ('Mulu Assefa Primary Hospital', 'MASPH'),
    ('Nekemte  comprehensive specialized General Hospital', 'NKCSGH'),
    ('Nifasmewecha Primary Hospital', 'NFSMPH'),
    ('Nigist Eleni M/M/referral Hospital', 'NGE'),
    ('Oda Primary Hospital', 'ODPH'),
    ('Queen Zewuditu Primary Hospital', 'QZDPH'),
    ('Quiha general hospital', 'QGH'),
    ('Qunite Primary Hospital', 'QNTPH'),
    ('Robe Didea General Hospital', 'RDD'),
    ('Robe Didea Primary Hospital', 'RBD'),
    ('Robe General Hospital', 'RBGH'),
    ('Saja General Hospital', 'SJGH'),
    ('Samre Primary Hospital', 'SMRPH'),
    ('Sandafa Primary Hospital', 'SDFPH'),
    ('Sawla General General Hospital', 'SWL'),
    ('Sayint Primary Hospital', 'SNTPH'),
    ('Seka Primary Hospital', 'SKA'),
    ('Selekleka primary hospital', 'SPH'),
    ('Semema Primary Hospital', 'SMMPH'),
    ('Semera Health Center', 'SMR'),
    ('Setema Primary Hospital', 'STMPH'),
    ('Shahura Primary Hospital', 'SHRPH'),
    ('Shashamane specialized Comprehensive Hospital', 'SHM'),
    ('Shedeho meket Primary Hospital', 'SDHMPH'),
    ('Shegaw Motta General Hospital', 'SGMTGH'),
    ('Shenan Gibe General Hospital', 'SHG'),
    ('Sheno Primary Hospital', 'SHNPH'),
    ('Shewarobit Primary Hospital', 'SHWRPH'),
    ('Simbeleta Health center', 'SMBL'),
    ('Sire Primary Hospital', 'SRPH'),
    ('SLLAA Adigudem Primary Hospital', 'SLLAA_ADG'),
    ('SLLAA Ayder Referral Hospital', 'SLLAA_Ayd'),
    ('SLLAA Hagereselam Primary Hospital', 'SLLAA_HGS'),
    ('SLLAA Mekelle General Hospital', 'SLLAA_MGH'),
    ('SLL Assist AI', 'SLLAA'),
    ('St Lukas General Hospital', 'STLKGH'),
    ('St. mary general hospital', 'StMGH'),
    ('Sude Primary Hospital', 'SDPH'),
    ('Suhul2 general hospital', 'SGH'),
    ('Suhul general hospital', 'ShGH'),
    ('Taltele Primary Hospital', 'TLTPH'),
    ('Tefera Hailu General Hospital', 'TFRHGH'),
    ('Tenta Primary Hospital', 'TNTPH'),
    ('Tepi General Hospital', 'TP'),
    ('Tercha General Hospital', 'TRC'),
    ('Test2', 'Test2'),
    ('Tibebe Ghion Referral', 'TBG'),
    ('Tora Primary Hospital', 'TRPH'),
    ('Tulubolo Primary Hospital', 'TLBPH'),
    ('University of Gondar Referral Hospital', 'UOGRH'),
    ('Uraga Primary Hospital', 'URGPH'),
    ('Wadela Primary Hospital', 'WDLPH'),
    ('Waliso General Hospital', 'WLSGH'),
    ('Welkite University Specialized Teaching Hospital', 'WLK'),
    ('Wogdi Primary Hospital', 'WGDPH'),
    ('Wogera Primary Hospital', 'WGRPH'),
    ('Wolayta dsodo T and R Hospital', 'WSD'),
    ('Woldia CSH', 'WLD'),
    ('Wollega University Referral Hospital', 'WLGURH'),
    ('Worabe CSH', 'WRB'),
    ('Wotera Primary Hospital', 'WRTPH'),
    ('Wukro general hospital', 'WGH'),
    ('Wukromaray primary hospital', 'WmPH'),
    ('Yabelo General Hospital', 'YBLGH'),
    ('Yechila primary hospital', 'YPH'),
    ('Yirba Primary Hospital', 'YRBPH'),
    ('Yirga chefe Primary Hospital', 'YRCFPH'),
    ('Yirgalem GH', 'YRG'),
)

FACILITY_CODES = dict(FACILITIES)

# Phase 1 Learning Sites (IMNID_Facility_Status_dashboard_EMR_aligned_v3.xlsx:
# 10 in 'Learning Site EMR' + 10 in 'Learning site DHIS2' = 20 facilities).
# Only these facilities expose/allow the merged "EMR to NID" (NCF -> NID) neonatal option.
LEARNING_SITE_FACILITY_CODES = frozenset({
    # Learning Site EMR (10)
    "DUB",     # Dubti Primary/General Hospital
    "MKP",     # Meki Primary Hospital
    "ADMT",    # Adama Hospital Medical College / Adama Teaching Hospital
    "BT",      # Batu Primary/General Hospital
    "OLC",     # Olenchity Primary Hospital
    "TUL",     # Tula Primary Hospital
    "ADR",     # Adare GH / General Hospital
    "KRM",     # Karamara Primary / General Hospital
    "JJU",     # Jigjiga University Sultana Shake Hassen Yebere CSH (Jijiga referral hospital)
    "HWS",     # Hawassa U/CSH
    # Learning site DHIS2 (10)
    "APH",     # Adigudom primary hospital
    "HsPH",    # Hagereselam primary hospital
    "MKG",     # Mekelle General Hospital
    "ARH",     # Ayder referral hospital
    "DOR",     # Dore Bafano Primary hospital
    "DNG",     # Dangela PH
    "FLG",     # Felegehiwot Referral
    "IJB",     # Injibara General Hospital
    "MRW",     # Merawi PH
    "ASYT",    # Ayssaita Primary Hospital
})

_LEARNING_SITE_CODES_UPPER = frozenset(c.upper() for c in LEARNING_SITE_FACILITY_CODES)

LEARNING_SITE_NAME_ALIASES: Dict[str, str] = {
    "dubti primary hospital": "DUB",
    "dubti general hospital": "DUB",
    "meki primary hospital": "MKP",
    "adama hospital medical college": "ADMT",
    "adama teaching hospital": "ADMT",
    "batu general hospital": "BT",
    "batu primary hospital": "BT",
    "olenciti hospital": "OLC",
    "olenchity primary hospital": "OLC",
    "tula primary hospital": "TUL",
    "adare general hospital": "ADR",
    "adare gh": "ADR",
    "karamara": "KRM",
    "karamara primary hospital": "KRM",
    "karamara general hospital": "KRM",
    "jijiga referral hospital": "JJU",
    "jigjiga university sultana shake hassen yebere comprehensive specialized hospital": "JJU",
    "hawassa university comprehensive specialized hospital": "HWS",
    "hawassa u/csh": "HWS",
    "adigudom primary hospital": "APH",
    "hagereselam primary hospital": "HSPH",
    "mekelle general hospital": "MKG",
    "ayder referral hospital": "ARH",
    "dore bafano primary hospital": "DOR",
    "dangela ph": "DNG",
    "felegehiwot referral": "FLG",
    "injibara general hospital": "IJB",
    "merawi ph": "MRW",
    "ayssaita primary hospital": "ASYT",
}

NEONATAL_TARGET_OPTIONS = ("ncf", "nid")
DEFAULT_NEONATAL_TARGET = "ncf"


def _norm_facility_key(name: str) -> str:
    return " ".join(str(name or "").strip().casefold().split())


def is_learning_site_facility(facility_code: str = "", facility_name: str = "") -> bool:
    """Return True iff the facility is one of the 20 Phase 1 IMNID Learning Sites."""
    code_norm = str(facility_code or "").strip().upper()
    if code_norm and code_norm in _LEARNING_SITE_CODES_UPPER:
        return True
    name_norm = _norm_facility_key(facility_name)
    if not name_norm:
        return False
    if name_norm in LEARNING_SITE_NAME_ALIASES:
        return True
    mapped_code = FACILITY_CODES.get(str(facility_name or "").strip(), "").strip().upper()
    if mapped_code and mapped_code in _LEARNING_SITE_CODES_UPPER:
        return True
    for k, v in FACILITY_CODES.items():
        if _norm_facility_key(k) == name_norm and v.strip().upper() in _LEARNING_SITE_CODES_UPPER:
            return True
    return False


MATERNAL_VISIT_TYPE_MARKERS = (
    "delivery",
    "labour",
    "labor",
    "obs",
    "obstetric",
    "gyn",
    "gynecology",
    "gynaecology",
    "maternity",
    "mch",
    "anc",
    "pnc",
    "postnatal",
    "postpartum",
)
NEONATAL_VISIT_TYPE_MARKERS = ("nicu", "neonatal", "ncu", "newborn")


def normalize_visit_type_names(
    visit_type_name: Optional[Any] = None,
    visit_type_names: Optional[Any] = None,
) -> list:
    """Normalize single string, comma-delimited string, or list of visit type names into an ordered unique list."""
    raw_items: list = []

    def _collect(val: Any) -> None:
        if val is None:
            return
        if isinstance(val, (list, tuple, set)):
            for elem in val:
                _collect(elem)
            return
        text = str(val).strip()
        if not text:
            return
        # Support legacy/DB stored comma- or semicolon-delimited visit types
        parts = [p.strip() for p in re.split(r"[,;]+", text) if p.strip()]
        raw_items.extend(parts)

    if visit_type_names is not None:
        _collect(visit_type_names)
    if not raw_items and visit_type_name is not None:
        _collect(visit_type_name)

    deduped: list = []
    seen: set = set()
    for item in raw_items:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def format_visit_type_label(
    visit_type_name: Optional[Any] = None,
    visit_type_names: Optional[Any] = None,
) -> str:
    """Format one or more visit type names into a canonical display string."""
    names = normalize_visit_type_names(visit_type_name=visit_type_name, visit_type_names=visit_type_names)
    return ", ".join(names)


def canonical_visit_type_key(
    visit_type_name: Optional[Any] = None,
    visit_type_names: Optional[Any] = None,
) -> str:
    """Order-independent canonical key for watermarks/checkpoints; identical to legacy key for single types."""
    names = normalize_visit_type_names(visit_type_name=visit_type_name, visit_type_names=visit_type_names)
    if not names:
        return ""
    if len(names) == 1:
        return names[0].strip().lower()
    return ",".join(sorted(n.strip().lower() for n in names))


def _classify_single_visit_type(name: str) -> str:
    low = str(name or "").strip().casefold()
    if not low:
        return ""
    if any(marker in low for marker in NEONATAL_VISIT_TYPE_MARKERS):
        return NEONATAL_PROGRAM
    if any(marker in low for marker in MATERNAL_VISIT_TYPE_MARKERS):
        return MATERNAL_PROGRAM
    return ""


def determine_program_from_visit_types(
    visit_type_name: Optional[Any] = None,
    visit_type_names: Optional[Any] = None,
) -> str:
    """Resolve DHIS2 program across one or multiple selected visit types.

    Neutral visit types (e.g. IPD, OPD, Ward) inherit the program of companion
    maternal/neonatal visit types. Mixing Maternal and Neonatal visit types in one
    run raises ValueError to prevent cross-program contamination.
    """
    names = normalize_visit_type_names(visit_type_name=visit_type_name, visit_type_names=visit_type_names)
    programs = set()
    for name in names:
        prog = _classify_single_visit_type(name)
        if prog:
            programs.add(prog)
    if len(programs) > 1:
        raise ValueError(
            f"Cannot mix Maternal and Neonatal visit types in a single sync run: {', '.join(names)}."
        )
    return next(iter(programs), "")


def is_neonatal_visit_type(
    visit_type_name: Optional[Any] = "",
    visit_type_names: Optional[Any] = None,
) -> bool:
    """Return True iff the visit type selection maps to the Neonatal Care Form (NICU/neonatal/NCU)."""
    try:
        return (
            determine_program_from_visit_types(
                visit_type_name=visit_type_name,
                visit_type_names=visit_type_names,
            )
            == NEONATAL_PROGRAM
        )
    except ValueError:
        return False


def normalize_neonatal_target(raw: Optional[str]) -> str:
    """Normalize neonatal destination ('ncf' default or 'nid')."""
    low = str(raw or DEFAULT_NEONATAL_TARGET).strip().lower()
    if low in ("nid", "to_nid", "emr_to_nid", "ncf_to_nid"):
        return "nid"
    if low in ("ncf", "to_ncf", "emr_to_ncf", ""):
        return "ncf"
    raise ValueError("neonatal_target must be 'ncf' or 'nid'.")


def validate_neonatal_target_for_run(
    neonatal_target: Optional[str],
    facility_code: str = "",
    facility_name: str = "",
    visit_type_name: Optional[Any] = "",
    visit_type_names: Optional[Any] = None,
) -> str:
    """Normalize neonatal_target and enforce Phase 1 Learning Site + NICU constraints."""
    # Also surface conflicting maternal + neonatal multi-visit selections immediately
    determine_program_from_visit_types(
        visit_type_name=visit_type_name,
        visit_type_names=visit_type_names,
    )
    norm = normalize_neonatal_target(neonatal_target)
    if norm == "nid":
        if not is_learning_site_facility(facility_code=facility_code, facility_name=facility_name):
            raise ValueError(
                "EMR to NID sync is only available for Phase 1 Learning Site facilities."
            )
        if not is_neonatal_visit_type(visit_type_name=visit_type_name, visit_type_names=visit_type_names):
            raise ValueError(
                "EMR to NID sync is only available when Visit Type is NICU / neonatal."
            )
    return norm

STAGE_NAME_ALIASES = {
    "Medication sheet": "Medication and intervention",
    "Neonatal Medication Adminstration Sheet": "Medication and intervention",
    "Neonatal Intervention Sheet": "Medication and intervention",
    "Neonatal Discharge care form": "Discharge care form",
    "Neonatal Nurse followup Sheet": "Nurse followup Sheet",
}


def normalize_stage_name(name: str) -> str:
    cleaned = str(name or "").strip()
    return STAGE_NAME_ALIASES.get(cleaned, cleaned)

MATERNAL_COMPUTED_DIAGNOSIS_HEADERS = (
    "Diagnosis :: Obstetric complications",
    "Diagnosis :: Amniotic fluid abnormalities",
    "Diagnosis :: Obstetric complications Others",
)

DIAGNOSIS_OBSTETRIC_COMPLICATIONS_HEADER = "Diagnosis :: Obstetric complications"
DIAGNOSIS_AMNIOTIC_FLUID_HEADER = "Diagnosis :: Amniotic fluid abnormalities"
DIAGNOSIS_OBSTETRIC_COMPLICATIONS_OTHER_HEADER = "Diagnosis :: Obstetric complications Others"

MATERNAL_DIAGNOSIS_SOURCE_HEADERS = ("diagnoses",)

DIAGNOSIS_METADATA_VALUES = {
    "primary", "secondary", "confirmed", "presumed", "false", "true",
}


def normalize_program_value(value: str) -> str:
    cleaned = " ".join(str(value or "").strip().split())
    lower = cleaned.casefold()
    if "aloraifnkng" in lower or "maternal inpatient data" in lower:
        return MATERNAL_PROGRAM
    if "qyjkpoueg9f" in lower or "neonatal care form" in lower:
        return NEONATAL_PROGRAM
    return cleaned


def parse_date_flexibly(raw_val: Optional[Any]) -> Optional[Any]:
    if not raw_val:
        return None
    val_str = str(raw_val).strip()
    iso_prefix = val_str[:10]
    from datetime import datetime
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(iso_prefix, fmt)
        except Exception:
            pass
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(val_str, fmt)
        except Exception:
            pass
    return None


def calculate_age_at_date(birthdate_val: Optional[Any], visit_date_val: Optional[Any]) -> Optional[int]:
    if not birthdate_val or not visit_date_val:
        return None
    try:
        b_dt = parse_date_flexibly(birthdate_val)
        v_dt = parse_date_flexibly(visit_date_val)
        if not b_dt or not v_dt:
            return None
        age = v_dt.year - b_dt.year - ((v_dt.month, v_dt.day) < (b_dt.month, b_dt.day))
        return max(0, age)
    except Exception:
        return None


def is_patient_eligible_for_program(
    gender: Optional[str],
    age_val: Optional[Any],
    program_value: str,
    birthdate: Optional[Any] = None,
    visit_date: Optional[Any] = None,
) -> bool:
    import re
    norm_program = normalize_program_value(program_value)
    norm_gender = str(gender or "").strip().casefold()

    # Calculate exact age at visit date if birthdate and visit_date exist
    age_at_visit = calculate_age_at_date(birthdate, visit_date)

    parsed_general_age: Optional[float] = None
    if age_val is not None:
        cleaned_age = str(age_val).strip()
        match = re.search(r"^\d+(\.\d+)?", cleaned_age)
        if match:
            try:
                parsed_general_age = float(match.group(0))
            except ValueError:
                parsed_general_age = None

    if norm_program == MATERNAL_PROGRAM:
        # Delivery visit:
        # A. Sex must be Female (if explicitly male, exclude)
        if norm_gender in ("m", "male"):
            return False

        # B. Age on visit date must be >= 14 (or general age >= 14 if age was edited in OpenMRS)
        if age_at_visit is not None:
            if age_at_visit < 14 and (parsed_general_age is None or parsed_general_age < 14):
                return False
        elif parsed_general_age is not None:
            if parsed_general_age < 14:
                return False
        return True

    if norm_program == NEONATAL_PROGRAM:
        # NICU visit:
        # Age at NICU visit date must be 0 years (< 1 year)
        if age_at_visit is not None:
            if age_at_visit >= 1:
                return False
        elif parsed_general_age is not None:
            if parsed_general_age >= 1:
                return False
        return True

    return True
