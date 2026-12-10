from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import sys

if getattr(sys, "frozen", False):
    base_dir = Path(getattr(sys, "_MEIPASS", sys.executable)).resolve()
    if base_dir.is_file():
        base_dir = base_dir.parent
    candidates = [
        base_dir / "backend" / "modules" / "interop" / "Resources",
        base_dir / "_internal" / "backend" / "modules" / "interop" / "Resources",
        Path(getattr(sys, "_MEIPASS", "")).resolve() / "backend" / "modules" / "interop" / "Resources",
        Path(__file__).resolve().parents[1] / "Resources",
    ]
    RESOURCES_DIR = next((c for c in candidates if c.is_dir()), candidates[-1])
else:
    RESOURCES_DIR = Path(__file__).resolve().parents[1] / "Resources"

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

WORKSPACE_METADATA_PATH = Path(__file__).resolve().parents[1] / "Metadata" / "metadata.json"

DEFAULT_PROGRAM_SPECS = {
    MATERNAL_PROGRAM: {
        "mapping_path": (
            RESOURCES_DIR / "O3" / "EMR-DHIS2 Tracker O3 Maternal Mapping.xlsx"
            if (RESOURCES_DIR / "O3" / "EMR-DHIS2 Tracker O3 Maternal Mapping.xlsx").exists()
            else RESOURCES_DIR / "EMR-DHIS2 Tracker Maternal Mapping.xlsx"
        ),
        "dictionary_path": (
            WORKSPACE_METADATA_PATH
            if WORKSPACE_METADATA_PATH.exists()
            else RESOURCES_DIR / "MID data disctionary.xlsx"
        ),
    },
    NEONATAL_PROGRAM: {
        "mapping_path": (
            RESOURCES_DIR / "O3" / "EMR-DHIS2 Tracker O3 Neonatal Mapping.xlsx"
            if (RESOURCES_DIR / "O3" / "EMR-DHIS2 Tracker O3 Neonatal Mapping.xlsx").exists()
            else RESOURCES_DIR / "EMR-DHIS2 Tracker Neonatal Mapping.xlsx"
        ),
        "dictionary_path": (
            WORKSPACE_METADATA_PATH
            if WORKSPACE_METADATA_PATH.exists()
            else RESOURCES_DIR / "NCF data disctionary.xlsx"
        ),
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

try:
    from backend.modules.interop.config import (
        DEFAULT_NEONATAL_TARGET,
        LEARNING_SITE_FACILITY_CODES,
        LEARNING_SITE_NAME_ALIASES,
        NEONATAL_TARGET_OPTIONS,
        is_learning_site_facility,
        is_neonatal_visit_type,
        normalize_neonatal_target,
        validate_neonatal_target_for_run,
    )
except ImportError:
    from config import (  # type: ignore[no-redef]
        DEFAULT_NEONATAL_TARGET,
        LEARNING_SITE_FACILITY_CODES,
        LEARNING_SITE_NAME_ALIASES,
        NEONATAL_TARGET_OPTIONS,
        is_learning_site_facility,
        is_neonatal_visit_type,
        normalize_neonatal_target,
        validate_neonatal_target_for_run,
    )

# Facilities across the three DHIS2 sheets in IMNID Sites Excel workbooks
# (resolved against backend/modules/interop/Resources/metadata.json organisationUnits)
# that transitioned from DHIS2 Tracker to OpenMRS 3 and require <FacilityCode>1000<MRN>
# instead of <FacilityCode>0000<MRN> to prevent Record ID collisions.
O3_DHIS2_MIGRATED_FACILITY_CODES = frozenset({
    # IMNID_Facility_Status_dashboard_EMR_aligned_v3.xlsx -> Learning site DHIS2 (10)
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
    # IMNID_Facility_Status_dashboard_EMR_aligned_v3.xlsx -> Platform Site DHIS2 (57)
    "ABD",     # Abiadi General Hospital
    "AGH",     # Adigrat University CSH (Adigrat general hospital in metadata)
    "AsPH",    # Adishu primary hospital
    "AwGH",    # Adwa general hospital
    "DTPH",    # Dr Tsegay G/her primary hospital
    "EaPH",    # Edaga-arbi primary hospital
    "EgPH",    # Endabaguna primary hospital
    "FRW",     # Freweyni primary hospital
    "HzPH",    # Hawzen primary hospital
    "LKGH",    # Lemlem Karl general hospital
    "MPH",     # Mekoni primary hospital
    "MelPH",   # Meles primary hospital
    "QGH",     # Quiha general hospital
    "SPH",     # Selekleka primary hospital
    "StMGH",   # St. mary general hospital
    "ShGH",    # Suhul general hospital
    "WGH",     # Wukro general hospital
    "WmPH",    # Wukromaray primary hospital
    "YPH",     # Yechila primary hospital
    "AGR",     # Agaro General Hospital
    "AMG",     # Ambo General Hospital
    "ARN",     # Arsi Negelle Primary Hospital
    "BKJ",     # Bokoji Primary Hospital
    "DDO",     # Dedo Primary Hospital
    "DDL",     # Dodola Primary Hospital
    "GD",      # Gedo General Hospital
    "GNC",     # Ginchi Primary Hospital
    "GDR",     # Guder Primary Hospital
    "KRS",     # Kersa Primary Hospital
    "LKA",     # Loke Ada Primary Hospital
    "MOD",     # Melka Oda General Hospital
    "RDD",     # Robe Didea General Hospital
    "AAL",     # Addis Alem PH
    "AZ",      # Addis Zemen PH
    "BR",      # Burie PH
    "CHG",     # Chagni PH
    "DMK",     # Debere Markos referral hospital
    "DBT",     # Debre Tabor referral Hospital
    "DSN",     # Debresina Primary Hospital
    "DJN",     # Dejen PH
    "DNB",     # Deneba Primary Hospital
    "DRB",     # Durbetie PH
    "FNS",     # Fenote selam General Hospital
    "HIK",     # Haik PH
    "KBO",     # Kobo PH
    "LMM",     # Lumamie PH
    "MRS",     # Meressa Primary Hospital
    "TBG",     # Tibebe Ghion Referral
    "WLD",     # Woldia CSH
    "DBGM",    # Dr.Bogalech Memorial GH
    "WRB",     # Worabe CSH
    "BN",      # Bona GH
    "DAY",     # Daye GH
    "WSD",     # Wolayta dsodo T and R Hospital
    "MTP",     # Mizan tepi teacing Hospital
    "TP",      # Tepi General Hospital
    "TRC",     # Tercha General Hospital
    # Phase_2_IMNID_Openmrs_03_Implementation_Tracker (1).xlsx -> DHIS2 Facilities (23)
    "SDHMPH",  # Shedeho meket Primary Hospital
    "SHRPH",   # Shahura Primary Hospital
    "TFRHGH",  # Tefera Hailu General Hospital
    "SNTPH",   # Sayint Primary Hospital
    "WGDPH",   # Wogdi Primary Hospital
    "JMPH",    # Jama Primary Hospital
    "TNTPH",   # Tenta Primary Hospital
    "EBNPH",   # Ebinate Primary Hospital
    "LBLGH",   # Lalibela General Hospital
    "WDLPH",   # Wadela Primary Hospital
    "DLGPH",   # Delgi Primary Hospital
    "DMBPH",   # Dembia Primary Hospital
    "AYKPH",   # Ayekel Primary Hospital
    "MTMPH",   # Metema Primary Hospital
    "DBRKGH",  # Debark General Hospital
    "WGRPH",   # Wogera Primary Hospital
    "AMDWPH",  # Amdework Primary Hospital
    "KLLPH",   # Kellala Primary Hospital
    "QZDPH",   # Queen Zewuditu Primary Hospital
    "SHWRPH",  # Shewarobit Primary Hospital
    "ATYPH",   # Ataye Primary Hospital
    "DAMBPH",  # Dr Ambachew Primary Hospital
    "ADBTPH",  # Andabet Primary Hospital
})
_O3_DHIS2_MIGRATED_CODES_UPPER = frozenset(c.upper() for c in O3_DHIS2_MIGRATED_FACILITY_CODES)


def is_o3_dhis2_migrated_facility(facility_code: str) -> bool:
    """Return True when an O3 facility previously used DHIS2 Tracker and requires 1000+MRN."""
    cleaned = str(facility_code or "").strip()
    if not cleaned:
        return False
    resolved = FACILITY_CODES.get(cleaned, cleaned).strip()
    return bool(resolved and resolved.upper() in _O3_DHIS2_MIGRATED_CODES_UPPER)


def normalize_o3_record_id_for_facility(org_unit_code: str, record_id: str) -> str:
    """Rewrite legacy <Code>0000<6-digit MRN> to <Code>1000<6-digit MRN> for migrated O3 sites."""
    import re
    val = str(record_id or "").strip()
    code = str(org_unit_code or "").strip()
    if not val or not code:
        return val
    resolved = FACILITY_CODES.get(code, code).strip()
    if not resolved or not is_o3_dhis2_migrated_facility(resolved):
        return val
    m = re.fullmatch(re.escape(resolved) + r"0(0{3}\d{6})", val, flags=re.IGNORECASE)
    if m:
        return f"{val[:len(resolved)]}1{m.group(1)}"
    return val

STAGE_NAME_ALIASES = {
    "Medication sheet": "Medication and intervention",
    "Neonatal Medication Adminstration Sheet": "Medication and intervention",
    "Neonatal Intervention Sheet": "Medication and intervention",
    "NICU Medication Adminstration Sheet": "Medication and intervention",
    "NICU Medication Administration Sheet": "Medication and intervention",
    "NICU Intervention Sheet": "Medication and intervention",
    "Neonatal Discharge care form": "Discharge care form",
    "NICU Discharge care form": "Discharge care form",
    "NICU Discharge Care Form": "Discharge care form",
    "Neonatal discharge form": "Discharge care form",
    "NICU discharge form": "Discharge care form",
    "Neonatal Nurse followup Sheet": "Nurse followup Sheet",
    "NICU Nurse followup Sheet": "Nurse followup Sheet",
}


def normalize_stage_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        return ""
    lower_map = {k.casefold(): v for k, v in STAGE_NAME_ALIASES.items()}
    return lower_map.get(cleaned.casefold(), cleaned)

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
