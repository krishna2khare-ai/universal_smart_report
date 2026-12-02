"""Analyte catalogue for the synthetic lab-report corpus (FR-SYN-01, FR-SYN-03).

Each analyte carries the name as printed in each layout ("s1": test name with
specimen/method text in parentheses, the way the real S1 report prints it;
"pack": the short names of test_documents/smart_report_test_pack/), its unit
per layout (None = Unit column left blank), the printed reference range, and
the answer-key metadata (specimen, acceptable panels / normalized names,
forbidden LOINC codes = conflations under FR-NORM-04, percent/absolute kind).

All values are generated; nothing here comes from a real patient.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from scripts.synthetic.oracle import EN_DASH

S1 = "s1"
PACK = "pack"


@dataclass(frozen=True)
class Between:
    low: float
    high: float
    dec: int = 0


@dataclass(frozen=True)
class Below:
    limit: float
    dec: int = 0


@dataclass(frozen=True)
class Above:
    limit: float
    dec: int = 0


@dataclass(frozen=True)
class Text:
    s1: str
    pack: str


Ref = Between | Below | Above | Text


@dataclass(frozen=True)
class Analyte:
    key: str
    family: str
    s1_name: str
    pack_name: str
    specimen: str
    panels: tuple[str, ...]
    normalized: tuple[str, ...]
    unit_s1: str | None
    unit_pack: str | None
    ref: Ref | dict[str, Ref]
    dec: int = 1
    value_type: str = "numeric"
    choices: tuple[str, ...] = ()
    graded: bool = True
    gen: tuple[float, float] | None = None
    step: float | None = None
    pad: int = 0
    pack_group: str | None = None
    forbidden: tuple[str, ...] = ()
    kind: str | None = None

    def name(self, layout: str) -> str:
        return self.s1_name if layout == S1 else self.pack_name

    def unit(self, layout: str) -> str | None:
        return self.unit_s1 if layout == S1 else self.unit_pack

    def reference(self, sex: str) -> Ref:
        return self.ref[sex] if isinstance(self.ref, dict) else self.ref


def format_number(value: float, dec: int, group: str | None = None, pad: int = 0) -> str:
    """Print a number the way a lab does: fixed decimals, optional zero pad, optional grouping."""
    text = f"{value:.{dec}f}"
    whole, _, frac = text.partition(".")
    if pad:
        whole = whole.zfill(pad)
    if group == "intl":
        whole = f"{int(whole):,}"
    elif group == "indian" and len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        pairs = []
        while len(head) > 2:
            pairs.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join([head, *pairs, tail]) if head else ",".join([*pairs, tail])
    return f"{whole}.{frac}" if frac else whole


def format_reference(ref: Ref, layout: str, group: str | None = None) -> str:
    grouping = group if layout == PACK else None
    if isinstance(ref, Text):
        return ref.s1 if layout == S1 else ref.pack
    if isinstance(ref, Between):
        low = format_number(ref.low, ref.dec, grouping)
        high = format_number(ref.high, ref.dec, grouping)
        return f"{low}-{high}" if layout == S1 else f"{low} - {high}"
    sign = "<" if isinstance(ref, Below) else ">"
    limit = format_number(ref.limit, ref.dec, grouping)
    return f"{sign}{limit}" if layout == S1 else f"{sign} {limit}"


def generate_number(analyte: Analyte, ref: Ref, rng: random.Random, abnormal_rate: float = 0.25) -> float:
    """A plausible value: mostly inside the printed range, some outside, a few exactly on a bound."""
    if analyte.gen is not None:
        low, high = analyte.gen
        value = rng.uniform(low, high)
    elif isinstance(ref, Between):
        roll = rng.random()
        if roll < 0.06:
            value = rng.choice([ref.low, ref.high])
        elif roll < 0.06 + abnormal_rate:
            if rng.random() < 0.5 and ref.low > 0:
                value = ref.low * rng.uniform(0.72, 0.94)
            else:
                value = ref.high * rng.uniform(1.06, 1.35)
        else:
            value = rng.uniform(ref.low, ref.high)
    elif isinstance(ref, Below):
        abnormal = rng.random() < abnormal_rate
        value = ref.limit * (rng.uniform(1.06, 1.45) if abnormal else rng.uniform(0.5, 0.94))
    elif isinstance(ref, Above):
        abnormal = rng.random() < abnormal_rate
        value = ref.limit * (rng.uniform(0.65, 0.94) if abnormal else rng.uniform(1.06, 1.6))
    else:
        raise ValueError(f"{analyte.key}: numeric analyte with a text reference needs gen=")
    if analyte.step:
        value = round(value / analyte.step) * analyte.step
    return round(value, analyte.dec)


def pick_choice(analyte: Analyte, rng: random.Random) -> tuple[str, int]:
    """(value, index): index 0 is the usual unremarkable result."""
    if rng.random() < 0.6 or len(analyte.choices) == 1:
        return analyte.choices[0], 0
    index = rng.randrange(1, len(analyte.choices))
    return analyte.choices[index], index


CBC = ("Complete Blood Count", "CBC")
RED_INDICES = CBC + ("Red Cell Indices",)
DIFF_PCT = ("Differential Count", "Differential Leucocyte Count", "Leucocytes", "Complete Blood Count")
DIFF_ABS = ("Differential Count", "Absolute Differential Count", "Leucocytes", "Complete Blood Count")
PLATELETS = ("Platelets", "Platelet Indices", "Complete Blood Count")
URINE_PHYSICAL = ("Urinalysis", "Urine Routine Analysis", "Urine Routine Examination", "Physical Examination")
URINE_CHEMICAL = ("Urinalysis", "Urine Routine Analysis", "Urine Routine Examination", "Chemical Examination")
URINE_MICRO = ("Urinalysis", "Urine Routine Analysis", "Urine Routine Examination", "Microscopy", "Urine Microscopy")
LFT = ("Liver Function Test", "LFT", "Liver Function Tests", "Liver Profile")
KFT = ("Kidney Function Test", "KFT", "Renal Function Test", "RFT", "Kidney Profile")
ELECTROLYTES = ("Electrolytes", "Serum Electrolytes") + KFT
LIPID = ("Lipid Profile", "Lipid Panel")
THYROID = ("Thyroid Profile", "Thyroid Function Test", "TFT")
SUGAR = ("Blood Sugar", "Glucose", "Diabetes Profile", "Biochemistry")
SEROLOGY = ("Serology", "Immunology", "Infectious Disease Serology")
DENGUE = ("Dengue Profile", "Dengue Serology") + SEROLOGY

MICROSCOPY_RANGES = ("0-1", "1-2", "2-3", "2-4", "3-5", "4-6", "8-10")

_ANALYTES = [
    # ---- HEMATOLOGY: CBC ----
    Analyte("hb", "hematology", "Haemoglobin (Hb)(Photometric measurement)", "Hemoglobin", "blood", CBC,
            ("hemoglobin", "haemoglobin"), "gm%", "g/dL",
            {"Male": Between(13.0, 17.0, 1), "Female": Between(12.0, 15.0, 1)},
            forbidden=("4548-4", "17856-6")),
    Analyte("rbc", "hematology", "RBC COUNT (Electric Impedance method)", "RBC Count", "blood", CBC,
            ("red blood cell count", "rbc count", "erythrocyte count", "red blood cells"),
            "mill/cu.mm", "million/µL", {"Male": Between(4.5, 5.5, 1), "Female": Between(3.8, 4.8, 1)}, dec=2,
            forbidden=("5821-4", "13945-1", "5808-1")),
    Analyte("pcv", "hematology", "PCV (Packed Cell Volume)(Calculated)", "Hematocrit (PCV)", "blood", CBC,
            ("hematocrit", "haematocrit", "packed cell volume"), "%", "%",
            {"Male": Between(40, 50), "Female": Between(36, 46)}),
    Analyte("mcv", "hematology", "MCV (Mean Corpuscular Volume)(Derived from RBC Histogram)", "MCV", "blood",
            RED_INDICES, ("mean corpuscular volume", "mcv"), "fL", "fL", Between(83, 101)),
    Analyte("mch", "hematology", "MCH (Mean Corpuscular Hb)(Calculated)", "MCH", "blood", RED_INDICES,
            ("mean corpuscular hemoglobin", "mean corpuscular haemoglobin", "mch"), "pg", "pg", Between(27, 32)),
    Analyte("mchc", "hematology", "MCHC (Mean Corpuscular Hb Concn.)(Calculated)", "MCHC", "blood", RED_INDICES,
            ("mean corpuscular hemoglobin concentration", "mean corpuscular haemoglobin concentration", "mchc"),
            "%", "g/dL", Between(31.5, 34.5, 1)),
    Analyte("rdw_sd", "hematology", "RDW -SD(Red Cell Distribution Width) (Calculated)", "RDW-SD", "blood",
            RED_INDICES, ("red cell distribution width - sd", "rdw-sd", "red cell distribution width sd",
                          "red blood cell distribution width sd"), "fL", "fL", Between(39, 46)),
    # The real S1 layout prints an EN DASH here; the answer key stores the folded text (COMPARISON RULE).
    Analyte("rdw_cv", "hematology", f"RDW {EN_DASH}CV (Red Cell Distribution Width)(Calculated)", "RDW-CV",
            "blood", RED_INDICES, ("red cell distribution width - cv", "rdw-cv", "red cell distribution width cv",
                                   "red blood cell distribution width cv"), "%", "%", Between(11.6, 14.0, 1)),
    Analyte("wbc", "hematology", "Total Leucocytes (WBC) Count(Electric Impedance method)", "Total WBC Count",
            "blood", CBC + ("Leucocytes", "White Blood Cells"),
            ("white blood cell count", "total leukocyte count", "total leucocyte count", "wbc count", "leukocytes"),
            "cells/cu.mm", "cells/µL", Between(4000, 10000), dec=0, step=100, pack_group="intl",
            forbidden=("5821-4", "30405-5")),
    Analyte("anc", "hematology", "Absolute Neutrophils Count(Calculated)", "Absolute Neutrophil Count", "blood",
            DIFF_ABS, ("absolute neutrophil count", "neutrophils absolute", "neutrophils (absolute)"),
            "cells/cu.mm", "cells/µL", Between(2000, 7000), dec=0, pack_group="intl", kind="absolute",
            forbidden=("770-8", "26511-6")),
    Analyte("alc", "hematology", "Absolute Lymphocyte Count (calculated)", "Absolute Lymphocyte Count", "blood",
            DIFF_ABS, ("absolute lymphocyte count", "lymphocytes absolute", "lymphocytes (absolute)"),
            "cells/cu.mm", "cells/µL", Between(1000, 3000), dec=0, pack_group="intl", kind="absolute",
            forbidden=("736-9", "26478-8")),
    Analyte("amc", "hematology", "Absolute Monocyte Count(calculated)", "Absolute Monocyte Count", "blood",
            DIFF_ABS, ("absolute monocyte count", "monocytes absolute", "monocytes (absolute)"),
            "cells/cu.mm", "cells/µL", Between(200, 1000), dec=0, pack_group="intl", kind="absolute",
            forbidden=("5905-5", "26485-3")),
    Analyte("aec", "hematology", "Absolute Eosinophil Count(calculated)", "Absolute Eosinophil Count", "blood",
            DIFF_ABS, ("absolute eosinophil count", "eosinophils absolute", "eosinophils (absolute)"),
            "cells/cu.mm", "cells/µL", Between(20, 500), dec=0, kind="absolute", forbidden=("713-8", "26450-7")),
    Analyte("abc", "hematology", "Absolute Basophil Count(calculated)", "Absolute Basophil Count", "blood",
            DIFF_ABS, ("absolute basophil count", "basophils absolute", "basophils (absolute)"),
            "cells/cu.mm", "cells/µL", Between(20, 100), dec=0, kind="absolute", forbidden=("706-2", "30180-4")),
    Analyte("neut", "hematology", "Neutrophils(Electric Impedance method)", "Neutrophils", "blood", DIFF_PCT,
            ("neutrophils", "neutrophils %", "neutrophils percent", "neutrophils (%)"), "%", "%", Between(40, 80),
            dec=0, pad=2, kind="percent", forbidden=("751-8", "26499-4")),
    Analyte("lymph", "hematology", "Lymphocytes(Electric Impedance method)", "Lymphocytes", "blood", DIFF_PCT,
            ("lymphocytes", "lymphocytes %", "lymphocytes percent", "lymphocytes (%)"), "%", "%", Between(20, 40),
            dec=0, pad=2, kind="percent", forbidden=("731-0", "26474-7")),
    Analyte("mono", "hematology", "Monocytes(Electric Impedance method)", "Monocytes", "blood", DIFF_PCT,
            ("monocytes", "monocytes %", "monocytes percent", "monocytes (%)"), "%", "%", Between(2, 10),
            dec=0, pad=2, kind="percent", forbidden=("742-7", "26484-6")),
    Analyte("eos", "hematology", "Eosinophils(Electric Impedance method)", "Eosinophils", "blood", DIFF_PCT,
            ("eosinophils", "eosinophils %", "eosinophils percent", "eosinophils (%)"), "%", "%", Between(1, 6),
            dec=0, pad=2, kind="percent", forbidden=("711-2", "26449-9")),
    Analyte("baso", "hematology", "Basophils(Electric Impedance method)", "Basophils", "blood", DIFF_PCT,
            ("basophils", "basophils %", "basophils percent", "basophils (%)"), "%", "%", Between(0, 2),
            dec=0, pad=2, kind="percent", forbidden=("704-7", "26444-0")),
    Analyte("plt", "hematology", "Platelet count", "Platelet Count", "blood", PLATELETS,
            ("platelet count", "platelets"), "cells/cu.mm", "/cu.mm", Between(150000, 410000), dec=0, step=1000,
            pack_group="indian"),
    Analyte("mpv", "hematology", "MPV (Mean Platelet Volume)", "MPV", "blood", PLATELETS,
            ("mean platelet volume", "mpv"), "fL", "fL", Between(7.5, 11.5, 1)),
    Analyte("pdw", "hematology", "PDW", "PDW", "blood", PLATELETS, ("platelet distribution width", "pdw"),
            "fL", "fL", Between(9.0, 17.0, 1)),
    Analyte("plcr", "hematology", "PLCR", "P-LCR", "blood", PLATELETS,
            ("platelet large cell ratio", "p-lcr", "plcr"), "%", "%", Between(13.0, 43.0, 1)),
    Analyte("pct", "hematology", "PCT", "PCT (Plateletcrit)", "blood", PLATELETS,
            ("plateletcrit", "pct (plateletcrit)", "platelet crit"), "%", "%", Between(0.17, 0.35, 3), dec=3,
            forbidden=("33959-8", "75241-0")),
    Analyte("esr", "hematology", "ESR (Erythrocyte Sedimentation Rate)(Westergren method)", "ESR", "blood",
            ("ESR", "Erythrocyte Sedimentation Rate", "Complete Blood Count"),
            ("erythrocyte sedimentation rate", "esr"), "mm/hr", "mm/hr",
            {"Male": Between(0, 15), "Female": Between(0, 20)}, dec=0),
    # ---- CLINICAL PATHOLOGY: urine routine ----
    Analyte("u_volume", "urine", "Volume", "Volume", "urine", URINE_PHYSICAL,
            ("urine volume", "volume of urine", "urine specimen volume"), None, None, Text("NA", "NA"),
            value_type="text", choices=("20ML", "25ML", "30ML", "40ML", "50ML"), graded=False),
    Analyte("u_colour", "urine", "Colour", "Colour", "urine", URINE_PHYSICAL,
            ("urine color", "urine colour", "color of urine", "colour of urine"), None, None,
            Text("Straw/Pale Yellow", "Pale Yellow"), value_type="qualitative",
            choices=("PALE YELLOW", "STRAW", "YELLOW", "DARK YELLOW", "AMBER"), graded=False),
    Analyte("u_appearance", "urine", "Appearance", "Appearance", "urine", URINE_PHYSICAL,
            ("urine appearance", "appearance of urine", "urine clarity"), None, None, Text("Clear", "Clear"),
            value_type="qualitative", choices=("CLEAR", "SLIGHTLY TURBID", "TURBID", "HAZY")),
    Analyte("u_sg", "urine", "Specific Gravity (Strip method/Bromthymol blue)", "Specific Gravity", "urine",
            URINE_PHYSICAL, ("urine specific gravity", "specific gravity of urine", "specific gravity"),
            None, None, Between(1.015, 1.025, 3), dec=3, gen=(1.005, 1.030)),
    Analyte("u_ph", "urine", "Reaction, pH (Strip method, Double indicator system)", "pH", "urine",
            URINE_PHYSICAL, ("urine ph", "ph of urine", "urine reaction (ph)"), None, None,
            Text("ACIDIC", "5.0 - 8.0"), dec=1, gen=(5.0, 7.5), forbidden=("11558-4", "2744-1")),
    Analyte("u_blood", "urine", "BLOOD (Strip, Tetramethylbenzidine/Benzidine test)", "Blood", "urine",
            URINE_CHEMICAL, ("urine blood", "blood in urine", "urine occult blood", "urine hemoglobin",
                             "urine haemoglobin"), None, None, Text("Absent", "Negative"),
            value_type="qualitative", choices=("ABSENT", "TRACE", "PRESENT (+)"), forbidden=("718-7", "789-8")),
    Analyte("u_protein", "urine", "PROTEINS (Strip method, Tetrabromophenol/sulphosalicylic acid)", "Protein",
            "urine", URINE_CHEMICAL, ("urine protein", "protein in urine", "urine proteins"), None, None,
            Text("Absent", "Negative"), value_type="qualitative", choices=("ABSENT", "TRACE", "1+", "2+"),
            forbidden=("2885-2", "1751-7")),
    Analyte("u_bilirubin", "urine", "BILE PIGMENTS (Strip, Dichloroaniline diazonium/Fouchets)", "Bilirubin",
            "urine", URINE_CHEMICAL, ("urine bilirubin", "bilirubin in urine", "urine bile pigments",
                                      "bile pigments"), None, None, Text("Absent", "Negative"),
            value_type="qualitative", choices=("ABSENT", "PRESENT"), forbidden=("1975-2", "1968-7")),
    Analyte("u_ketones", "urine", "KETONE BODIES (Strip, Sodium nitroprusside/Rothera's test)", "Ketones",
            "urine", URINE_CHEMICAL, ("urine ketones", "ketones in urine", "urine ketone bodies", "ketone bodies"),
            None, None, Text("Absent", "Negative"), value_type="qualitative", choices=("ABSENT", "TRACE", "POSITIVE")),
    Analyte("u_glucose", "urine", "GLUCOSE (Strip, Glucose oxidase Peroxidase/Benedict's test)", "Glucose",
            "urine", URINE_CHEMICAL, ("urine glucose", "glucose in urine"), None, None, Text("Absent", "Negative"),
            value_type="qualitative", choices=("ABSENT", "TRACE", "1+", "POSITIVE"), forbidden=("2345-7", "2339-0")),
    Analyte("u_bile_salts", "urine", "BILE SALTS (Hay's sulphur test)", "Bile Salts", "urine", URINE_CHEMICAL,
            ("urine bile salts", "bile salts in urine", "bile salts"), None, None, Text("Absent", "Absent"),
            value_type="qualitative", choices=("ABSENT", "PRESENT"), forbidden=("14628-2",)),
    Analyte("u_urobilinogen", "urine", "UROBILINOGEN (Strip, Ehrlich's reaction)", "Urobilinogen", "urine",
            URINE_CHEMICAL, ("urine urobilinogen", "urobilinogen in urine", "urobilinogen"), None, None,
            Text("Normal", "Normal"), value_type="qualitative", choices=("NORMAL", "INCREASED")),
    Analyte("u_nitrite", "urine", "NITRITE (Strip, Griess test)", "Nitrite", "urine", URINE_CHEMICAL,
            ("urine nitrite", "nitrite in urine", "nitrite"), None, None, Text("Negative", "Negative"),
            value_type="qualitative", choices=("NEGATIVE", "POSITIVE")),
    Analyte("u_pus", "urine", "WHITE CELLS / PUS CELLS (Manual microscopy)", "Pus Cells", "urine", URINE_MICRO,
            ("urine white blood cells", "urine wbc", "pus cells", "urine pus cells",
             "leukocytes in urine sediment", "urine leukocytes"), None, "/hpf", Text("1-3/hpf", "0 - 5"),
            value_type="range", choices=MICROSCOPY_RANGES, forbidden=("6690-2", "26464-8", "804-5")),
    Analyte("u_epithelial", "urine", "EPITHELIAL CELL (Manual microscopy)", "Epithelial Cells", "urine",
            URINE_MICRO, ("urine epithelial cells", "epithelial cells in urine", "epithelial cells"), None, "/hpf",
            Text("2-4/hpf", "0 - 5"), value_type="range", choices=("1-2", "2-3", "0-1", "3-4", "4-6")),
    Analyte("u_rbc", "urine", "RBCS (Manual microscopy)", "RBC", "urine", URINE_MICRO,
            ("urine red blood cells", "urine rbc", "red blood cells in urine", "urine erythrocytes"), None, "/hpf",
            Text("0-2/hpf", "0 - 2"), value_type="range", choices=("NIL", "0-1", "1-2", "2-3", "4-6"),
            forbidden=("789-8", "26453-1")),
    Analyte("u_casts", "urine", "CASTS (Manual Microscopy)", "Casts", "urine", URINE_MICRO,
            ("urine casts", "casts in urine", "casts"), None, None, Text("Nil", "Nil"), value_type="qualitative",
            choices=("NIL", "HYALINE CASTS FEW")),
    Analyte("u_crystals", "urine", "CRYSTALS (Manual microscopy)", "Crystals", "urine", URINE_MICRO,
            ("urine crystals", "crystals in urine", "crystals"), None, None, Text("Nil", "Nil"),
            value_type="qualitative", choices=("NIL", "CALCIUM OXALATE FEW", "AMORPHOUS URATES")),
    Analyte("u_bacteria", "urine", "BACTERIA (Manual microscopy)", "Bacteria", "urine", URINE_MICRO,
            ("urine bacteria", "bacteria in urine", "bacteria"), None, None, Text("Absent", "Absent"),
            value_type="qualitative", choices=("ABSENT", "PRESENT", "FEW")),
    # ---- BIOCHEMISTRY: sugar ----
    Analyte("glucose_f", "biochemistry", "Glucose Fasting (Plasma, Hexokinase method)", "Fasting Plasma Glucose",
            "plasma", SUGAR, ("fasting glucose", "glucose fasting", "fasting blood glucose",
                              "fasting plasma glucose", "glucose"), "mg/dL", "mg/dL", Between(70, 100), dec=0,
            forbidden=("2350-7", "5792-7")),
    Analyte("glucose_pp", "biochemistry", "Glucose Post Prandial (Plasma, Hexokinase method)",
            "Post Prandial Plasma Glucose", "plasma", SUGAR,
            ("post prandial glucose", "glucose post prandial", "postprandial glucose", "2 hour glucose"),
            "mg/dL", "mg/dL", Between(70, 140), dec=0, forbidden=("2350-7", "5792-7")),
    Analyte("hba1c", "biochemistry", "HbA1c (Glycated Haemoglobin)(HPLC method)", "HbA1c", "blood",
            ("HbA1c", "Glycated Hemoglobin", "Diabetes Profile", "Biochemistry"),
            ("hba1c", "hemoglobin a1c", "glycated hemoglobin", "glycated haemoglobin", "glycosylated hemoglobin"),
            "%", "%", Between(4.0, 5.6, 1), forbidden=("718-7",)),
    # ---- BIOCHEMISTRY: kidney ----
    Analyte("urea", "kidney", "Blood Urea (Serum, Urease-GLDH method)", "Urea", "serum", KFT,
            ("urea", "blood urea", "serum urea"), "mg/dL", "mg/dL", Between(17, 43), dec=0),
    Analyte("bun", "kidney", "Blood Urea Nitrogen (BUN)(Calculated)", "BUN", "serum", KFT,
            ("blood urea nitrogen", "bun", "urea nitrogen"), "mg/dL", "mg/dL", Between(7, 20), dec=1),
    Analyte("creatinine", "kidney", "Creatinine (Serum, Jaffe kinetic method)", "Creatinine", "serum", KFT,
            ("creatinine", "serum creatinine"), "mg/dL", "mg/dL",
            {"Male": Between(0.7, 1.3, 1), "Female": Between(0.6, 1.1, 1)}, dec=2, forbidden=("2161-8", "14683-7")),
    Analyte("uric_acid", "kidney", "Uric Acid (Serum, Uricase-POD method)", "Uric Acid", "serum", KFT,
            ("uric acid", "serum uric acid", "urate"), "mg/dL", "mg/dL",
            {"Male": Between(3.5, 7.2, 1), "Female": Between(2.6, 6.0, 1)}),
    Analyte("sodium", "kidney", "Sodium (Na+)(Serum, ISE Indirect)", "Sodium", "serum", ELECTROLYTES,
            ("sodium", "serum sodium"), "mmol/L", "mmol/L", Between(136, 145), dec=0, forbidden=("2955-3",)),
    Analyte("potassium", "kidney", "Potassium (K+)(Serum, ISE Indirect)", "Potassium", "serum", ELECTROLYTES,
            ("potassium", "serum potassium"), "mmol/L", "mmol/L", Between(3.5, 5.1, 1), forbidden=("2828-2",)),
    Analyte("chloride", "kidney", "Chloride (Cl-)(Serum, ISE Indirect)", "Chloride", "serum", ELECTROLYTES,
            ("chloride", "serum chloride"), "mmol/L", "mmol/L", Between(98, 107), dec=0),
    Analyte("calcium", "kidney", "Calcium Total (Serum, Arsenazo III method)", "Calcium", "serum",
            KFT + ("Biochemistry",), ("calcium", "total calcium", "serum calcium"), "mg/dL", "mg/dL",
            Between(8.6, 10.3, 1)),
    # ---- BIOCHEMISTRY: liver ----
    Analyte("bil_total", "liver", "Bilirubin Total (Serum, Diazo method)", "Bilirubin Total", "serum", LFT,
            ("total bilirubin", "bilirubin total", "serum bilirubin"), "mg/dL", "mg/dL", Between(0.3, 1.2, 1),
            dec=2, forbidden=("5770-3", "1977-8", "1968-7")),
    Analyte("bil_direct", "liver", "Bilirubin Direct (Serum, Diazo method)", "Bilirubin Direct", "serum", LFT,
            ("direct bilirubin", "bilirubin direct", "conjugated bilirubin"), "mg/dL", "mg/dL",
            Between(0.0, 0.3, 1), dec=2, forbidden=("1975-2", "5770-3")),
    Analyte("bil_indirect", "liver", "Bilirubin Indirect (Calculated)", "Bilirubin Indirect", "serum", LFT,
            ("indirect bilirubin", "bilirubin indirect", "unconjugated bilirubin"), "mg/dL", "mg/dL",
            Between(0.2, 0.9, 1), dec=2),
    Analyte("ast", "liver", "SGOT / AST (Aspartate Aminotransferase)(IFCC without P5P)", "SGOT (AST)", "serum", LFT,
            ("aspartate aminotransferase", "ast", "sgot"), "U/L", "U/L", Below(40), dec=0, forbidden=("1742-6",)),
    Analyte("alt", "liver", "SGPT / ALT (Alanine Aminotransferase)(IFCC without P5P)", "SGPT (ALT)", "serum", LFT,
            ("alanine aminotransferase", "alt", "sgpt"), "U/L", "U/L", Below(41), dec=0, forbidden=("1920-8",)),
    Analyte("alp", "liver", "Alkaline Phosphatase (ALP)(IFCC AMP buffer)", "Alkaline Phosphatase", "serum", LFT,
            ("alkaline phosphatase", "alp"), "U/L", "U/L", Between(40, 129), dec=0),
    Analyte("ggt", "liver", "Gamma GT (GGT)(IFCC method)", "GGT", "serum", LFT,
            ("gamma glutamyl transferase", "ggt", "gamma gt"), "U/L", "U/L", Below(60), dec=0),
    Analyte("protein_total", "liver", "Total Protein (Serum, Biuret method)", "Total Protein", "serum", LFT,
            ("total protein", "serum total protein", "protein total"), "g/dL", "g/dL", Between(6.4, 8.3, 1),
            forbidden=("2888-6", "5804-0")),
    Analyte("albumin", "liver", "Albumin (Serum, BCG dye binding)", "Albumin", "serum", LFT,
            ("albumin", "serum albumin"), "g/dL", "g/dL", Between(3.5, 5.2, 1), forbidden=("1754-1", "14957-5")),
    Analyte("globulin", "liver", "Globulin (Calculated)", "Globulin", "serum", LFT, ("globulin", "serum globulin"),
            "g/dL", "g/dL", Between(2.0, 3.5, 1)),
    Analyte("ag_ratio", "liver", "A/G Ratio (Calculated)", "A/G Ratio", "serum", LFT,
            ("albumin/globulin ratio", "a/g ratio", "albumin globulin ratio"), None, None, Between(1.0, 2.1, 1),
            dec=2),
    # ---- BIOCHEMISTRY: lipid ----
    Analyte("chol_total", "lipid", "Cholesterol Total (Serum, CHOD-PAP method)", "Total Cholesterol", "serum", LIPID,
            ("total cholesterol", "cholesterol total", "cholesterol"), "mg/dL", "mg/dL", Below(200), dec=0,
            forbidden=("2085-9", "13457-7")),
    Analyte("tg", "lipid", "Triglycerides (Serum, GPO-PAP method)", "Triglycerides", "serum", LIPID,
            ("triglycerides", "triglyceride"), "mg/dL", "mg/dL", Below(150), dec=0),
    Analyte("hdl", "lipid", "HDL Cholesterol (Direct method)", "HDL Cholesterol", "serum", LIPID,
            ("hdl cholesterol", "hdl", "high density lipoprotein cholesterol"), "mg/dL", "mg/dL",
            {"Male": Above(40), "Female": Above(50)}, dec=0, forbidden=("13457-7", "18262-6", "2093-3")),
    Analyte("ldl", "lipid", "LDL Cholesterol (Calculated)", "LDL Cholesterol", "serum", LIPID,
            ("ldl cholesterol", "ldl", "low density lipoprotein cholesterol"), "mg/dL", "mg/dL", Below(100),
            dec=0, forbidden=("2085-9",)),
    Analyte("vldl", "lipid", "VLDL Cholesterol (Calculated)", "VLDL Cholesterol", "serum", LIPID,
            ("vldl cholesterol", "vldl", "very low density lipoprotein cholesterol"), "mg/dL", "mg/dL",
            Between(5, 40), dec=0),
    Analyte("chol_hdl", "lipid", "Total Cholesterol / HDL Ratio (Calculated)", "Cholesterol / HDL Ratio", "serum",
            LIPID, ("cholesterol/hdl ratio", "total cholesterol/hdl ratio", "chol/hdl ratio"), None, None,
            Below(5.0, 1), dec=1),
    # ---- THYROID ----
    Analyte("t3", "thyroid", "T3 Total (Triiodothyronine)(CLIA)", "T3 (Total)", "serum", THYROID,
            ("triiodothyronine", "total t3", "t3 total", "t3"), "ng/dL", "ng/dL", Between(80, 200), dec=0,
            forbidden=("3051-0",)),
    Analyte("t4", "thyroid", "T4 Total (Thyroxine)(CLIA)", "T4 (Total)", "serum", THYROID,
            ("thyroxine", "total t4", "t4 total", "t4"), "µg/dL", "µg/dL", Between(5.1, 14.1, 1),
            forbidden=("3024-7",)),
    Analyte("tsh", "thyroid", "TSH (Thyroid Stimulating Hormone)(Ultrasensitive, CLIA)", "TSH", "serum", THYROID,
            ("thyroid stimulating hormone", "tsh", "thyrotropin"), "µIU/mL", "µIU/mL", Between(0.27, 4.20, 2),
            dec=2),
    Analyte("ft3", "thyroid", "Free T3 (FT3)(CLIA)", "Free T3", "serum", THYROID,
            ("free triiodothyronine", "free t3", "ft3"), "pg/mL", "pg/mL", Between(2.0, 4.4, 1), dec=2,
            forbidden=("3053-6",)),
    Analyte("ft4", "thyroid", "Free T4 (FT4)(CLIA)", "Free T4", "serum", THYROID,
            ("free thyroxine", "free t4", "ft4"), "ng/dL", "ng/dL", Between(0.93, 1.70, 2), dec=2,
            forbidden=("3026-2",)),
    # ---- SEROLOGY ----
    Analyte("dengue_ns1", "serology", "Dengue NS1 Antigen (Immunochromatography)", "Dengue NS1 Antigen", "serum",
            DENGUE, ("dengue ns1 antigen", "dengue ns1", "dengue virus ns1 antigen"), None, None,
            Text("Negative", "Negative"), value_type="qualitative", choices=("NEGATIVE", "POSITIVE")),
    Analyte("dengue_igm", "serology", "Dengue IgM Antibody (Immunochromatography)", "Dengue IgM Antibody", "serum",
            DENGUE, ("dengue igm antibody", "dengue igm", "dengue virus igm"), None, None,
            Text("Negative", "Negative"), value_type="qualitative", choices=("NEGATIVE", "POSITIVE")),
    Analyte("dengue_igg", "serology", "Dengue IgG Antibody (Immunochromatography)", "Dengue IgG Antibody", "serum",
            DENGUE, ("dengue igg antibody", "dengue igg", "dengue virus igg"), None, None,
            Text("Negative", "Negative"), value_type="qualitative", choices=("NEGATIVE", "POSITIVE")),
    Analyte("hbsag", "serology", "HBsAg (Hepatitis B Surface Antigen)(Card test)", "HBsAg", "serum", SEROLOGY,
            ("hepatitis b surface antigen", "hbsag"), None, None, Text("Non Reactive", "Non Reactive"),
            value_type="qualitative", choices=("NON REACTIVE", "REACTIVE")),
    Analyte("hiv", "serology", "HIV I & II Antibody (Card test)", "HIV 1 & 2 Antibody", "serum", SEROLOGY,
            ("hiv 1 and 2 antibody", "hiv antibody", "hiv i & ii antibody"), None, None,
            Text("Non Reactive", "Non Reactive"), value_type="qualitative", choices=("NON REACTIVE",)),
    Analyte("hcv", "serology", "HCV Antibody (Card test)", "Anti HCV Antibody", "serum", SEROLOGY,
            ("hepatitis c antibody", "hcv antibody", "anti hcv"), None, None, Text("Non Reactive", "Non Reactive"),
            value_type="qualitative", choices=("NON REACTIVE",)),
    Analyte("vdrl", "serology", "VDRL (RPR Card test)", "VDRL", "serum", SEROLOGY,
            ("vdrl", "syphilis reagin test", "rpr"), None, None, Text("Non Reactive", "Non Reactive"),
            value_type="qualitative", choices=("NON REACTIVE", "REACTIVE")),
    Analyte("crp", "serology", "CRP (C-Reactive Protein)(Turbidimetry)", "C-Reactive Protein (CRP)", "serum",
            SEROLOGY + ("Inflammatory Markers",), ("c-reactive protein", "crp"), "mg/L", "mg/L", Below(6.0, 1),
            dec=1, forbidden=("30522-7",)),
    Analyte("ra", "serology", "RA Factor (Rheumatoid Factor)(Turbidimetry)", "RA Factor", "serum", SEROLOGY,
            ("rheumatoid factor", "ra factor"), "IU/mL", "IU/mL", Below(14), dec=1),
    Analyte("aso", "serology", "ASO (Anti Streptolysin O)(Turbidimetry)", "ASO Titre", "serum", SEROLOGY,
            ("anti streptolysin o", "aso", "aso titre"), "IU/mL", "IU/mL", Below(200), dec=0),
    Analyte("widal_o", "serology", "Widal S. Typhi 'O' (Tube agglutination)", "Widal S. Typhi O", "serum",
            SEROLOGY + ("Widal Test",), ("salmonella typhi o antibody", "widal typhi o", "s. typhi o"), None, None,
            Text("<1:80", "< 1:80"), value_type="text", choices=("1:20", "1:40", "1:80", "1:160")),
    Analyte("widal_h", "serology", "Widal S. Typhi 'H' (Tube agglutination)", "Widal S. Typhi H", "serum",
            SEROLOGY + ("Widal Test",), ("salmonella typhi h antibody", "widal typhi h", "s. typhi h"), None, None,
            Text("<1:160", "< 1:160"), value_type="text", choices=("1:40", "1:80", "1:160", "1:320")),
]

ANALYTES: dict[str, Analyte] = {analyte.key: analyte for analyte in _ANALYTES}

DIFFERENTIAL = ("neut", "lymph", "mono", "eos", "baso")
ABSOLUTE_OF = {"anc": "neut", "alc": "lymph", "amc": "mono", "aec": "eos", "abc": "baso"}


def generate_values(keys: list[str], sex: str, rng: random.Random) -> dict[str, float | tuple[str, int]]:
    """Generate one coherent set of results: differentials sum to 100, derived values follow their inputs.

    Numeric analytes map to a float; non-numeric ones to (printed value, choice index).
    """
    values: dict[str, float | tuple[str, int]] = {}
    for key in keys:
        analyte = ANALYTES[key]
        if analyte.choices:
            values[key] = pick_choice(analyte, rng)
        else:
            values[key] = generate_number(analyte, analyte.reference(sex), rng)
    if any(key in values for key in DIFFERENTIAL):
        values.update(_differential(rng))
    if "wbc" in values:
        for absolute, percent in ABSOLUTE_OF.items():
            if absolute in values:
                values[absolute] = float(round(values["wbc"] * values[percent] / 100))
    _derive(values)
    return {key: values[key] for key in keys}


def _differential(rng: random.Random) -> dict[str, float]:
    while True:
        lymph = rng.randint(15, 45)
        mono = rng.randint(2, 12)
        eos = rng.randint(0, 8)
        baso = rng.randint(0, 2)
        neut = 100 - lymph - mono - eos - baso
        if 35 <= neut <= 85:
            return {"neut": float(neut), "lymph": float(lymph), "mono": float(mono), "eos": float(eos),
                    "baso": float(baso)}


def _derive(values: dict) -> None:
    if "urea" in values and "bun" in values:
        values["bun"] = round(values["urea"] / 2.14, 1)
    if {"bil_total", "bil_direct", "bil_indirect"} <= values.keys():
        direct = min(values["bil_direct"], round(values["bil_total"] * 0.45, 2))
        values["bil_direct"] = direct
        values["bil_indirect"] = round(values["bil_total"] - direct, 2)
    if {"protein_total", "albumin", "globulin"} <= values.keys():
        values["globulin"] = round(values["protein_total"] - values["albumin"], 1)
        if values["globulin"] <= 0.5:
            values["albumin"] = round(values["protein_total"] * 0.6, 1)
            values["globulin"] = round(values["protein_total"] - values["albumin"], 1)
        if "ag_ratio" in values:
            values["ag_ratio"] = round(values["albumin"] / values["globulin"], 2)
    if {"chol_total", "tg", "hdl", "ldl", "vldl"} <= values.keys():
        # Friedewald: total = HDL + LDL + TG/5, so the printed lipid panel is internally consistent.
        values["vldl"] = float(round(values["tg"] / 5))
        values["chol_total"] = float(values["hdl"] + values["ldl"] + values["vldl"])
        if "chol_hdl" in values:
            values["chol_hdl"] = round(values["chol_total"] / values["hdl"], 1)
