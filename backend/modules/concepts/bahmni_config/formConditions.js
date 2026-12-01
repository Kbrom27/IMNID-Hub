// Generated from DHIS2 program rules (HIDEFIELD / HIDESECTION) by dhis2_to_bahmni_concepts.py
// Copy to: bahmni_config/openmrs/apps/clinical/formConditions.js
// A field/section is hidden when ANY DHIS2 rule that targets it is true, otherwise it is shown.
Bahmni.ConceptSet.FormConditions.rules = (function () {
  // meta for the concepts whose values the rules read: t = c coded | m multi-select | b boolean | n numeric | t text
  var C = {
   "ANC Contact": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "ANC Visit ref": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "ANC visit": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "APGAR score known": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Adherent Clot": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Antibiotics administered?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Anticonvulsants administered?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Any abnormality from System Examination": {
    "codes": {
     "abdomen": "6",
     "central nervous system": "10",
     "chest": "4",
     "cvs": "5",
     "genitalia": "7",
     "heent": "1",
     "integumentary system": "8",
     "lgs": "3",
     "musculoskeletal system": "9",
     "neck": "2",
     "none": "0"
    },
    "names": {
     "0": "None",
     "1": "HEENT",
     "10": "CENTRAL NERVOUS SYSTEM",
     "2": "NECK",
     "3": "LGS",
     "4": "Chest",
     "5": "CVS",
     "6": "Abdomen",
     "7": "GENITALIA",
     "8": "INTEGUMENTARY SYSTEM",
     "9": "MUSCULOSKELETAL SYSTEM"
    },
    "t": "m"
   },
   "Apnea Prevention/Treatment": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Are multiple microorganisms cultured from the same CSF culture sample?": {
    "codes": {
     "no": "0",
     "yes - identified": "1",
     "yes - unidentified": "2"
    },
    "names": {
     "0": "No",
     "1": "Yes - Identified",
     "2": "Yes - Unidentified"
    },
    "t": "c"
   },
   "Are multiple microorganisms cultured from the same blood culture sample?": {
    "codes": {
     "no": "0",
     "yes - identified": "1",
     "yes - unidentified": "2"
    },
    "names": {
     "0": "No",
     "1": "Yes - Identified",
     "2": "Yes - Unidentified"
    },
    "t": "c"
   },
   "Asphyxia": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Assessment": {
    "codes": {
     "deteriorating": "3",
     "improving": "2",
     "other": "4",
     "the same": "1"
    },
    "names": {
     "1": "The same",
     "2": "Improving",
     "3": "Deteriorating",
     "4": "other"
    },
    "t": "c"
   },
   "Baby Hospital ID / Registration Number available?": {
    "codes": {
     "baby hospital id": "1",
     "registration number": "2"
    },
    "names": {
     "1": "Baby hospital ID",
     "2": "Registration Number"
    },
    "t": "m"
   },
   "Bilirubin tested?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Blood culture": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Blood culture for suspected sepsis": {
    "codes": {
     "done - culture negative": "1",
     "done - culture positive": "2",
     "done but unknown result": "3",
     "not done": "0"
    },
    "names": {
     "0": "Not Done",
     "1": "Done - Culture Negative",
     "2": "Done - Culture Positive",
     "3": "Done but Unknown Result"
    },
    "t": "c"
   },
   "Blood group done ref": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Blood sugar on admission known?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "CBC": {
    "codes": {
     "granulocyte": "2",
     "hemoglobin": "3",
     "not done": "0",
     "platelet": "4",
     "wbc": "1"
    },
    "names": {
     "0": "Not Done",
     "1": "WBC",
     "2": "Granulocyte",
     "3": "Hemoglobin",
     "4": "Platelet"
    },
    "t": "m"
   },
   "CBC n": {
    "codes": {
     "anc": "5",
     "hct": "3",
     "hg": "2",
     "not done": "0",
     "plt": "4",
     "wbc": "1"
    },
    "names": {
     "0": "Not Done",
     "1": "WBC",
     "2": "Hg",
     "3": "HCT",
     "4": "PLT",
     "5": "ANC"
    },
    "t": "m"
   },
   "CPAP Administered": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "CSF culture for suspected meningitis": {
    "codes": {
     "done - culture negative": "1",
     "done - culture positive": "2",
     "done but unknown result": "3",
     "not done": "0"
    },
    "names": {
     "0": "Not Done",
     "1": "Done - Culture Negative",
     "2": "Done - Culture Positive",
     "3": "Done but Unknown Result"
    },
    "t": "c"
   },
   "Co-existing Medical Complications": {
    "codes": {
     "asthma": "4",
     "bleeding disorders": "9",
     "cardiac disorders": "3",
     "chronic hypertension": "1",
     "chronic kidney disease": "7",
     "chronic liver disease": "6",
     "none": "0",
     "others (specify)": "10",
     "overt dm": "2",
     "thyroid disorders": "8",
     "tuberculosis": "5"
    },
    "names": {
     "0": "None",
     "1": "Chronic Hypertension",
     "10": "Others (Specify)",
     "2": "Overt DM",
     "3": "Cardiac disorders",
     "4": "Asthma",
     "5": "Tuberculosis",
     "6": "Chronic Liver Disease",
     "7": "Chronic Kidney Disease",
     "8": "Thyroid disorders",
     "9": "Bleeding disorders"
    },
    "t": "m"
   },
   "Coagulation profile": {
    "codes": {
     "inr": "3",
     "not done": "0",
     "pt": "1",
     "ptt": "2"
    },
    "names": {
     "0": "Not Done",
     "1": "PT",
     "2": "PTT",
     "3": "INR"
    },
    "t": "m"
   },
   "Culture Positive Organism (Blood)": {
    "codes": {
     "acinetobacter spp.": "5",
     "escherichia coli": "4",
     "group b streptococcus": "6",
     "klebsiella spp.": "2",
     "not indicated": "11",
     "other (specify below)": "99",
     "other fungal spp.": "9",
     "other gram-negatives": "7",
     "other streptococcus": "8",
     "pseudomonas spp.": "3",
     "staphylococcus aureus": "1"
    },
    "names": {
     "1": "Staphylococcus aureus",
     "11": "Not indicated",
     "2": "Klebsiella spp.",
     "3": "Pseudomonas spp.",
     "4": "Escherichia coli",
     "5": "Acinetobacter spp.",
     "6": "Group B Streptococcus",
     "7": "Other gram-negatives",
     "8": "Other Streptococcus",
     "9": "Other Fungal spp.",
     "99": "Other (specify below)"
    },
    "t": "c"
   },
   "Culture Positive Organism (CSF)": {
    "codes": {
     "acinetobacter spp.": "5",
     "escherichia coli": "4",
     "group b streptococcus": "6",
     "klebsiella spp.": "2",
     "not indicated": "11",
     "other (specify below)": "99",
     "other fungal spp.": "9",
     "other gram-negatives": "7",
     "other streptococcus": "8",
     "pseudomonas spp.": "3",
     "staphylococcus aureus": "1"
    },
    "names": {
     "1": "Staphylococcus aureus",
     "11": "Not indicated",
     "2": "Klebsiella spp.",
     "3": "Pseudomonas spp.",
     "4": "Escherichia coli",
     "5": "Acinetobacter spp.",
     "6": "Group B Streptococcus",
     "7": "Other gram-negatives",
     "8": "Other Streptococcus",
     "9": "Other Fungal spp.",
     "99": "Other (specify below)"
    },
    "t": "c"
   },
   "Culture Positive Organism(secondary):": {
    "codes": {
     "acinetobacter spp.": "5",
     "escherichia coli": "4",
     "group b streptococcus": "6",
     "klebsiella spp.": "2",
     "not indicated": "11",
     "not readable": "-3",
     "not recorded": "-1",
     "other <i>(specify below)</i>": "99",
     "other fungal spp.": "9",
     "other gram-negatives": "7",
     "other streptococcus": "8",
     "pseudomonas spp.": "3",
     "staphylococcus aureus": "1"
    },
    "names": {
     "-1": "Not recorded",
     "-3": "Not readable",
     "1": "Staphylococcus aureus",
     "11": "Not indicated",
     "2": "Klebsiella spp.",
     "3": "Pseudomonas spp.",
     "4": "Escherichia coli",
     "5": "Acinetobacter spp.",
     "6": "Group B Streptococcus",
     "7": "Other gram-negatives",
     "8": "Other Streptococcus",
     "9": "Other Fungal spp.",
     "99": "Other <i>(specify below)</i>"
    },
    "t": "c"
   },
   "Culture done": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Danger sign present": {
    "codes": {
     "fast breathing (≥60 breath per minute)": "1",
     "grunting": "4",
     "none": "0",
     "other": "5",
     "severe chest indrawing": "3",
     "slow breathing (≤ 30 breath per minute)": "2"
    },
    "names": {
     "0": "None",
     "1": "Fast breathing (≥60 breath per minute)",
     "2": "Slow breathing (≤ 30 breath per minute)",
     "3": "Severe chest indrawing",
     "4": "Grunting",
     "5": "other"
    },
    "t": "m"
   },
   "Delivery n": {
    "codes": {
     "assisted breech": "2",
     "caesarean section": "5",
     "forceps": "4",
     "svd": "1",
     "vacuum": "3"
    },
    "names": {
     "1": "SVD",
     "2": "Assisted Breech",
     "3": "Vacuum",
     "4": "Forceps",
     "5": "Caesarean Section"
    },
    "t": "c"
   },
   "Did breast milk feeding initiated? (either directly from the breast or indirectly expressed breast milk)": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Did direct breast feeding initiated? (put the baby on the chest of the mother with or without breastmilk feeding)": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Does the baby have seizures?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Does the infant receive mechanical ventilation?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Drug type mgso4": {
    "codes": {
     "if convulsion re occur/15min": "3",
     "loading dose 4gm iv + 10gm im": "1",
     "maintenance": "2",
     "maintenance post delivery": "4"
    },
    "names": {
     "1": "LOADING Dose 4gm IV + 10gm IM",
     "2": "Maintenance",
     "3": "If convulsion Re occur/15min",
     "4": "Maintenance Post delivery"
    },
    "t": "c"
   },
   "Dysmorphysim": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Estimated by: Obstetric Ultrasound ref": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Final Discharge Diagnosis/Cause of Death (Secondary)": {
    "codes": {
     "congenital malformations": "1",
     "infection": "3",
     "intrapartum-related": "4",
     "jaundice (pathological)": "5",
     "other (none of above)": "6",
     "prematurity": "2"
    },
    "names": {
     "1": "Congenital Malformations",
     "2": "Prematurity",
     "3": "Infection",
     "4": "Intrapartum-related",
     "5": "Jaundice (Pathological)",
     "6": "Other (None of Above)"
    },
    "t": "c"
   },
   "Final Discharge Diagnosis/Cause of Death (primary)": {
    "codes": {
     "congenital malformations": "1",
     "infection": "3",
     "intrapartum-related": "4",
     "jaundice (pathological)": "5",
     "other (none of above)": "6",
     "prematurity": "2"
    },
    "names": {
     "1": "Congenital Malformations",
     "2": "Prematurity",
     "3": "Infection",
     "4": "Intrapartum-related",
     "5": "Jaundice (Pathological)",
     "6": "Other (None of Above)"
    },
    "t": "c"
   },
   "First Reason for Admission": {
    "codes": {
     "\"birth asphyxia\"/ birth injury (neonatal working diagnosis)": "2",
     "congenital malformation (neonatal working diagnosis)": "1",
     "convulsions (danger signs)": "6",
     "cord red/sticky (danger signs)": "12",
     "jaundice (danger signs)": "9",
     "large baby (neonatal reasons)": "4",
     "not feeding/failure to suck (danger signs)": "13",
     "other (maternal reasons)": "22",
     "other (none of the above) - specify": "16",
     "pallor/severe anaemia (danger signs)": "11",
     "prom and maternal fever (maternal reasons)": "21",
     "respiratory distress/difficulty in breathing (danger signs)": "5",
     "small baby / preterm / low birthweight (neonatal working diagnosis)": "3",
     "suspected infection - sepsis/meningitis (neonatal working diagnosis)": "19",
     "temperature too high (danger signs)": "7",
     "temperature too low (danger signs)": "8",
     "tetanus (neonatal working diagnosis)": "20",
     "vomiting (danger signs)": "10"
    },
    "names": {
     "1": "Congenital Malformation (Neonatal working diagnosis)",
     "10": "Vomiting (Danger signs)",
     "11": "Pallor/Severe Anaemia (Danger signs)",
     "12": "Cord red/sticky (Danger signs)",
     "13": "Not feeding/Failure to suck (Danger signs)",
     "16": "Other (None of the above) - Specify",
     "19": "Suspected Infection - sepsis/meningitis (Neonatal working diagnosis)",
     "2": "\"Birth asphyxia\"/ Birth Injury (Neonatal working diagnosis)",
     "20": "Tetanus (Neonatal working diagnosis)",
     "21": "PROM and Maternal Fever (Maternal reasons)",
     "22": "Other (Maternal reasons)",
     "3": "Small Baby / Preterm / Low Birthweight (Neonatal working diagnosis)",
     "4": "Large Baby (Neonatal reasons)",
     "5": "Respiratory Distress/Difficulty in Breathing (Danger signs)",
     "6": "Convulsions (Danger signs)",
     "7": "Temperature too high (Danger signs)",
     "8": "Temperature too low (Danger signs)",
     "9": "Jaundice (Danger signs)"
    },
    "t": "c"
   },
   "Gestational Age": {
    "codes": {
     "early term": "3",
     "exact number of months, weeks or days": "1",
     "full term": "4",
     "late term": "5",
     "post-term": "6",
     "preterm": "2"
    },
    "names": {
     "1": "Exact number of months, weeks or days",
     "2": "Preterm",
     "3": "Early term",
     "4": "Full term",
     "5": "Late term",
     "6": "Post-term"
    },
    "t": "c"
   },
   "Gestational Age format": {
    "codes": {
     "number of months and weeks": "3",
     "number of months only": "2",
     "number of months, weeks and days": "4",
     "number of weeks and days": "5",
     "number of weeks only": "1"
    },
    "names": {
     "1": "Number of weeks only",
     "2": "Number of months only",
     "3": "Number of months and weeks",
     "4": "Number of months, weeks and days",
     "5": "Number of weeks and days"
    },
    "t": "c"
   },
   "Gravida": {
    "codes": {},
    "names": {},
    "t": "n"
   },
   "HIV Result": {
    "codes": {
     "+ve": "1",
     "-ve": "2"
    },
    "names": {
     "1": "+ve",
     "2": "-Ve"
    },
    "t": "c"
   },
   "HIV Test Result pp": {
    "codes": {
     "negative": "0",
     "not readable": "-3",
     "not recorded": "-1",
     "positive": "1",
     "unknown": "-2"
    },
    "names": {
     "-1": "Not recorded",
     "-2": "Unknown",
     "-3": "Not readable",
     "0": "Negative",
     "1": "Positive"
    },
    "t": "c"
   },
   "HIV Tested pp": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "HIV Testing Accepted": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "History of Abortion": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "IV fluids administered?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "IVF received": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "If culture positive - is antibiotic susceptibility testing done": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "If culture positive - is antibiotic susceptibility testing done CSF": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "If postnatal clinical gestational assessment - which method": {
    "codes": {
     "ballard method": "1",
     "dubowitz method": "2",
     "finnstrom method": "3",
     "other (specify below)": "4"
    },
    "names": {
     "1": "Ballard Method",
     "2": "Dubowitz Method",
     "3": "Finnstrom Method",
     "4": "Other (specify below)"
    },
    "t": "c"
   },
   "If yes - Apnea Prevention/Treatment Administered": {
    "codes": {
     "aminophylline": "2",
     "caffeine": "1",
     "other": "3"
    },
    "names": {
     "1": "Caffeine",
     "2": "Aminophylline",
     "3": "other"
    },
    "t": "m"
   },
   "If yes - select antibiotic(s)": {
    "codes": {
     "amikacin": "3",
     "amoxicillin": "11",
     "ampicillin": "10",
     "benzathine penicillin": "1",
     "cefalexin": "19",
     "cefixime": "20",
     "cefotaxime": "15",
     "ceftazidime": "5",
     "ceftriaxone": "4",
     "ciprofloxacin": "18",
     "clindamycin": "9",
     "cloxacillin": "17",
     "crystalline penicillin": "14",
     "flucloxacillin": "12",
     "gentamicin": "2",
     "levofloxacin": "16",
     "meropenem": "13",
     "metronidazole": "7",
     "other (specify below)": "99",
     "piperazine": "6",
     "tazobactam": "21",
     "vancomycin": "8"
    },
    "names": {
     "1": "Benzathine Penicillin",
     "10": "Ampicillin",
     "11": "Amoxicillin",
     "12": "Flucloxacillin",
     "13": "Meropenem",
     "14": "Crystalline Penicillin",
     "15": "Cefotaxime",
     "16": "Levofloxacin",
     "17": "Cloxacillin",
     "18": "Ciprofloxacin",
     "19": "Cefalexin",
     "2": "Gentamicin",
     "20": "Cefixime",
     "21": "Tazobactam",
     "3": "Amikacin",
     "4": "Ceftriaxone",
     "5": "Ceftazidime",
     "6": "Piperazine",
     "7": "Metronidazole",
     "8": "Vancomycin",
     "9": "Clindamycin",
     "99": "Other (specify below)"
    },
    "t": "m"
   },
   "If yes, on HAART ref": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Indication": {
    "codes": {
     "cpd": "2",
     "fetal distress": "1",
     "obstetric hemorrhage": "4",
     "others (specify)": "5",
     "previous uterine scar": "3"
    },
    "names": {
     "1": "Fetal distress",
     "2": "CPD",
     "3": "Previous Uterine Scar",
     "4": "Obstetric Hemorrhage",
     "5": "Others (Specify)"
    },
    "t": "c"
   },
   "Instrumental delivery": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Is the method used to calculate gestational age known?": {
    "codes": {},
    "names": {},
    "t": "b"
   },
   "Is the newborn from a singleton delivery": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Jaundice": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Kmc done": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "LNMP known": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "LNMP known n": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Liver function n": {
    "codes": {
     "alp": "1",
     "alt": "5",
     "ast": "6",
     "direct bilirubin": "2",
     "indirect bilirubin": "3",
     "not done": "0",
     "total bilirubin": "4"
    },
    "names": {
     "0": "Not Done",
     "1": "ALP",
     "2": "Direct Bilirubin",
     "3": "Indirect Bilirubin",
     "4": "Total Bilirubin",
     "5": "ALT",
     "6": "AST"
    },
    "t": "m"
   },
   "Liver function test": {
    "codes": {
     "alp": "3",
     "alt": "2",
     "ast": "1",
     "not done": "0"
    },
    "names": {
     "0": "Not Done",
     "1": "AST",
     "2": "ALT",
     "3": "ALP"
    },
    "t": "m"
   },
   "Maternal Chronic Conditions:": {
    "codes": {
     "diabetes": "1",
     "hypertension": "2",
     "none": "4",
     "other (specify below)": "99"
    },
    "names": {
     "1": "Diabetes",
     "2": "Hypertension",
     "4": "None",
     "99": "Other (specify below)"
    },
    "t": "m"
   },
   "Maternal date of birth (DOB) information": {
    "codes": {
     "day, month and year": "1",
     "month and year": "2",
     "year": "3"
    },
    "names": {
     "1": "Day, Month and Year",
     "2": "Month and Year",
     "3": "Year"
    },
    "t": "c"
   },
   "Maternal medication during pregnancy and labor": {
    "codes": {
     "antibiotic": "1",
     "betamethasone": "3",
     "dexamethasone": "2",
     "magnesium sulphate": "4",
     "none": "0",
     "other medication": "5"
    },
    "names": {
     "0": "None",
     "1": "Antibiotic",
     "2": "Dexamethasone",
     "3": "Betamethasone",
     "4": "Magnesium Sulphate",
     "5": "Other Medication"
    },
    "t": "m"
   },
   "Membrane Status": {
    "codes": {
     "i": "1",
     "r": "2"
    },
    "names": {
     "1": "I",
     "2": "R"
    },
    "t": "c"
   },
   "Mode of delivery": {
    "codes": {
     "cesarean delivery elective": "4",
     "cesarean delivery emergency": "3",
     "operative vaginal delivery": "2",
     "svd": "1"
    },
    "names": {
     "1": "SVD",
     "2": "Operative vaginal delivery",
     "3": "Cesarean delivery Emergency",
     "4": "Cesarean delivery Elective"
    },
    "t": "c"
   },
   "Mother HIV status n": {
    "codes": {
     "negative": "1",
     "positive": "2",
     "unknown": "3"
    },
    "names": {
     "1": "Negative",
     "2": "Positive",
     "3": "Unknown"
    },
    "t": "c"
   },
   "Mother PICT ref": {
    "codes": {
     "negative": "0",
     "positive": "1"
    },
    "names": {
     "0": "Negative",
     "1": "Positive"
    },
    "t": "c"
   },
   "Mother and newborn referred for care/support": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Neonatal resuscitation done": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Newborn status at discharge n": {
    "codes": {
     "alive": "1",
     "dead": "0"
    },
    "names": {
     "0": "Dead",
     "1": "Alive"
    },
    "t": "c"
   },
   "Number of Newborns": {
    "codes": {
     "other": "4",
     "single": "1",
     "triplet": "3",
     "twin": "2"
    },
    "names": {
     "1": "Single",
     "2": "Twin",
     "3": "Triplet",
     "4": "other"
    },
    "t": "c"
   },
   "Obstetric complications": {
    "codes": {
     "amniotic fluid abnormalities": "5",
     "aph": "4",
     "gdm": "3",
     "hdp": "1",
     "none": "0",
     "others (specify)": "6",
     "prom": "2"
    },
    "names": {
     "0": "None",
     "1": "HDP",
     "2": "PROM",
     "3": "GDM",
     "4": "APH",
     "5": "Amniotic fluid abnormalities",
     "6": "Others (Specify)"
    },
    "t": "m"
   },
   "Obstetric condition at delivery": {
    "codes": {
     "antepartum hemorrhage (aph)": "4",
     "eclampsia": "2",
     "hysterectomy": "9",
     "none": "0",
     "obstructed": "1",
     "other specify": "10",
     "postpartum hemorrhage (pph)": "3",
     "prolonged labor": "7",
     "prom / sepsis": "5",
     "repaired uterus": "8",
     "ruptured uterus": "6"
    },
    "names": {
     "0": "None",
     "1": "Obstructed",
     "10": "Other specify",
     "2": "Eclampsia",
     "3": "Postpartum Hemorrhage (PPH)",
     "4": "Antepartum Hemorrhage (APH)",
     "5": "PROM / Sepsis",
     "6": "Ruptured Uterus",
     "7": "Prolonged Labor",
     "8": "Repaired Uterus",
     "9": "Hysterectomy"
    },
    "t": "m"
   },
   "Other Laboratory Investigations": {
    "codes": {
     "blood film": "7",
     "hbsag": "2",
     "ldh": "5",
     "not done": "0",
     "peripheral morphology": "6",
     "pihct": "4",
     "rbs level": "8",
     "stool exam": "9"
    },
    "names": {
     "0": "Not Done",
     "2": "HBsAg",
     "4": "PIHCT",
     "5": "LDH",
     "6": "Peripheral Morphology",
     "7": "Blood film",
     "8": "RBS Level",
     "9": "Stool Exam"
    },
    "t": "m"
   },
   "Other(1)": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(1) CSF": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(2)": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(2) CSF": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(3)": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(3) CSF": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(4)": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(4) CSF": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(5)": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Other(5) CSF": {
    "codes": {
     "intermediate": "2",
     "not done": "0",
     "resistant": "1",
     "sensitive": "3"
    },
    "names": {
     "0": "Not Done",
     "1": "Resistant",
     "2": "Intermediate",
     "3": "Sensitive"
    },
    "t": "c"
   },
   "Oxygen Therapy Administered?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Past obstetric complications": {
    "codes": {
     "aph": "4",
     "gdm": "2",
     "hdp": "1",
     "none": "0",
     "others (specify)": "6",
     "pph": "5",
     "prom": "3"
    },
    "names": {
     "0": "None",
     "1": "HDP",
     "2": "GDM",
     "3": "PROM",
     "4": "APH",
     "5": "PPH",
     "6": "Others (Specify)"
    },
    "t": "m"
   },
   "Phototherapy Administered?": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Place of ANC Visit": {
    "codes": {
     "comprehensive health post": "3",
     "government hospital": "4",
     "health center": "2",
     "other (specify)": "5",
     "private clinic/hospital": "1"
    },
    "names": {
     "1": "Private Clinic/Hospital",
     "2": "Health Center",
     "3": "Comprehensive Health post",
     "4": "Government Hospital",
     "5": "Other (Specify)"
    },
    "t": "m"
   },
   "Place of delivery": {
    "codes": {
     "inborn": "1",
     "outborn": "2"
    },
    "names": {
     "1": "Inborn",
     "2": "Outborn"
    },
    "t": "c"
   },
   "Placenta Complete": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "RH ref": {
    "codes": {
     "negative": "0",
     "positive": "1"
    },
    "names": {
     "0": "Negative",
     "1": "Positive"
    },
    "t": "c"
   },
   "Raptured": {
    "codes": {
     "bloody": "3",
     "clear amniotic fluid": "2",
     "dry": "1",
     "meconium": "4"
    },
    "names": {
     "1": "Dry",
     "2": "Clear amniotic fluid",
     "3": "Bloody",
     "4": "Meconium"
    },
    "t": "c"
   },
   "Renal Function test": {
    "codes": {
     "bun": "2",
     "creatinine": "1",
     "not done": "0"
    },
    "names": {
     "0": "Not Done",
     "1": "Creatinine",
     "2": "BUN"
    },
    "t": "m"
   },
   "Renal function n": {
    "codes": {
     "bun": "1",
     "cr": "2",
     "not done": "0"
    },
    "names": {
     "0": "Not Done",
     "1": "BUN",
     "2": "CR"
    },
    "t": "m"
   },
   "Resuscitation in delivery room": {
    "codes": {
     "no": "0",
     "unknown": "-1",
     "yes": "1"
    },
    "names": {
     "-1": "Unknown",
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Second Reason for Admission": {
    "codes": {
     "\"birth asphyxia\"/ birth injury (neonatal working diagnosis)": "2",
     "congenital malformation (neonatal working diagnosis)": "1",
     "convulsions (danger signs)": "6",
     "cord red/sticky (danger signs)": "12",
     "jaundice (danger signs)": "9",
     "large baby (neonatal reasons)": "4",
     "not feeding/failure to suck (danger signs)": "13",
     "other (maternal reasons)": "22",
     "other (none of the above) - specify": "16",
     "pallor/severe anaemia (danger signs)": "11",
     "prom and maternal fever (maternal reasons)": "21",
     "respiratory distress/difficulty in breathing (danger signs)": "5",
     "small baby / preterm / low birthweight (neonatal working diagnosis)": "3",
     "suspected infection - sepsis/meningitis (neonatal working diagnosis)": "19",
     "temperature too high (danger signs)": "7",
     "temperature too low (danger signs)": "8",
     "tetanus (neonatal working diagnosis)": "20",
     "vomiting (danger signs)": "10"
    },
    "names": {
     "1": "Congenital Malformation (Neonatal working diagnosis)",
     "10": "Vomiting (Danger signs)",
     "11": "Pallor/Severe Anaemia (Danger signs)",
     "12": "Cord red/sticky (Danger signs)",
     "13": "Not feeding/Failure to suck (Danger signs)",
     "16": "Other (None of the above) - Specify",
     "19": "Suspected Infection - sepsis/meningitis (Neonatal working diagnosis)",
     "2": "\"Birth asphyxia\"/ Birth Injury (Neonatal working diagnosis)",
     "20": "Tetanus (Neonatal working diagnosis)",
     "21": "PROM and Maternal Fever (Maternal reasons)",
     "22": "Other (Maternal reasons)",
     "3": "Small Baby / Preterm / Low Birthweight (Neonatal working diagnosis)",
     "4": "Large Baby (Neonatal reasons)",
     "5": "Respiratory Distress/Difficulty in Breathing (Danger signs)",
     "6": "Convulsions (Danger signs)",
     "7": "Temperature too high (Danger signs)",
     "8": "Temperature too low (Danger signs)",
     "9": "Jaundice (Danger signs)"
    },
    "t": "c"
   },
   "Serum electrolyte": {
    "codes": {
     "ca": "3",
     "cl": "4",
     "k": "1",
     "na": "2",
     "not done": "0",
     "p": "5"
    },
    "names": {
     "0": "Not Done",
     "1": "K",
     "2": "Na",
     "3": "Ca",
     "4": "Cl",
     "5": "P"
    },
    "t": "m"
   },
   "Sign of respiratory distress": {
    "codes": {
     "chest indrawing": "2",
     "ic/sc retraction": "1",
     "nasal flaring": "3",
     "other": "4"
    },
    "names": {
     "1": "IC/SC retraction",
     "2": "Chest indrawing",
     "3": "Nasal flaring",
     "4": "other"
    },
    "t": "m"
   },
   "Significant events during current or previous pregnancy": {
    "codes": {
     "amniotic fluid abnormalities": "5",
     "aph": "4",
     "gdm": "3",
     "hdp": "1",
     "none": "0",
     "others (specify)": "6",
     "prom": "2"
    },
    "names": {
     "0": "None",
     "1": "HDP",
     "2": "PROM",
     "3": "GDM",
     "4": "APH",
     "5": "Amniotic fluid abnormalities",
     "6": "Others (Specify)"
    },
    "t": "m"
   },
   "Stool kmc f": {
    "codes": {
     "not pass": "2",
     "pass": "1"
    },
    "names": {
     "1": "pass",
     "2": "not pass"
    },
    "t": "c"
   },
   "Sub-Categories of Congenital Malformations n": {
    "codes": {
     "abdominal defects": "3",
     "chromosomal disorders": "8",
     "congenital cause but not able to specify": "6",
     "congenital heart defects": "7",
     "neural tube defects": "1",
     "orofacial cleft": "2",
     "other congential": "5",
     "talipes/club foot": "4"
    },
    "names": {
     "1": "Neural Tube Defects",
     "2": "Orofacial Cleft",
     "3": "Abdominal Defects",
     "4": "Talipes/Club Foot",
     "5": "Other Congential",
     "6": "Congenital Cause But Not Able to Specify",
     "7": "Congenital Heart Defects",
     "8": "Chromosomal Disorders"
    },
    "t": "c"
   },
   "Sub-Categories of Congenital Malformations(secondary):": {
    "codes": {
     "abdominal defects": "3",
     "chromosomal disorders": "8",
     "congenital cause but not able to specify": "6",
     "congenital heart defects": "7",
     "neural tube defects": "1",
     "orofacial cleft": "2",
     "other congential": "5",
     "talipes/club foot": "4"
    },
    "names": {
     "1": "Neural Tube Defects",
     "2": "Orofacial Cleft",
     "3": "Abdominal Defects",
     "4": "Talipes/Club Foot",
     "5": "Other Congential",
     "6": "Congenital Cause But Not Able to Specify",
     "7": "Congenital Heart Defects",
     "8": "Chromosomal Disorders"
    },
    "t": "c"
   },
   "Sub-Categories of Infection n": {
    "codes": {
     "culture-positive meningitis": "4",
     "culture-positive sepsis": "2",
     "infection cause but not able to specify": "9",
     "other infection": "8",
     "pneumonia": "5",
     "probable meningitis": "3",
     "probable sepsis": "1",
     "sars-cov-2 (covid-19)": "7",
     "tetanus": "6"
    },
    "names": {
     "1": "Probable Sepsis",
     "2": "Culture-Positive Sepsis",
     "3": "Probable Meningitis",
     "4": "Culture-Positive Meningitis",
     "5": "Pneumonia",
     "6": "Tetanus",
     "7": "SARS-CoV-2 (COVID-19)",
     "8": "Other Infection",
     "9": "Infection Cause But Not Able to Specify"
    },
    "t": "c"
   },
   "Sub-Categories of Infection(secondary):": {
    "codes": {
     "culture-positive meningitis": "4",
     "culture-positive sepsis": "2",
     "infection cause but not able to specify": "9",
     "other infection": "8",
     "pneumonia": "5",
     "probable meningitis": "3",
     "probable sepsis": "1",
     "sars-cov-2 (covid-19)": "7",
     "tetanus": "6"
    },
    "names": {
     "1": "Probable Sepsis",
     "2": "Culture-Positive Sepsis",
     "3": "Probable Meningitis",
     "4": "Culture-Positive Meningitis",
     "5": "Pneumonia",
     "6": "Tetanus",
     "7": "SARS-CoV-2 (COVID-19)",
     "8": "Other Infection",
     "9": "Infection Cause But Not Able to Specify"
    },
    "t": "c"
   },
   "Sub-Categories of Intrapartum-Related n": {
    "codes": {
     "birth injury (intrapartum-related)": "3",
     "intrapartum-related cause but not able to specify": "5",
     "meconium aspiration": "2",
     "neonatal hypoxic ischemic encephalopathy": "1",
     "other intrapartum-related": "4"
    },
    "names": {
     "1": "Neonatal Hypoxic Ischemic Encephalopathy",
     "2": "Meconium Aspiration",
     "3": "Birth Injury (Intrapartum-related)",
     "4": "Other Intrapartum-Related",
     "5": "Intrapartum-Related Cause But Not Able to Specify"
    },
    "t": "c"
   },
   "Sub-Categories of Intrapartum-Related(secondary):": {
    "codes": {
     "birth injury (intrapartum-related)": "3",
     "intrapartum-related cause but not able to specify": "5",
     "meconium aspiration": "2",
     "neonatal hypoxic ischemic encephalopathy": "1",
     "other intrapartum-related": "4"
    },
    "names": {
     "1": "Neonatal Hypoxic Ischemic Encephalopathy",
     "2": "Meconium Aspiration",
     "3": "Birth Injury (Intrapartum-related)",
     "4": "Other Intrapartum-Related",
     "5": "Intrapartum-Related Cause But Not Able to Specify"
    },
    "t": "c"
   },
   "Sub-Categories of Prematurity n": {
    "codes": {
     "intraventricular haemorrhage": "2",
     "necrotizing enterocolitis": "3",
     "other prematurity": "4",
     "prematurity cause but not able to specify": "5",
     "respiratory distress syndrome (of prematurity)": "1"
    },
    "names": {
     "1": "Respiratory Distress Syndrome (of Prematurity)",
     "2": "Intraventricular Haemorrhage",
     "3": "Necrotizing Enterocolitis",
     "4": "Other Prematurity",
     "5": "Prematurity Cause But Not Able to Specify"
    },
    "t": "c"
   },
   "Sub-Categories of Prematurity(secondary):": {
    "codes": {
     "intraventricular haemorrhage": "2",
     "necrotizing enterocolitis": "3",
     "other prematurity": "4",
     "prematurity cause but not able to specify": "5",
     "respiratory distress syndrome (of prematurity)": "1"
    },
    "names": {
     "1": "Respiratory Distress Syndrome (of Prematurity)",
     "2": "Intraventricular Haemorrhage",
     "3": "Necrotizing Enterocolitis",
     "4": "Other Prematurity",
     "5": "Prematurity Cause But Not Able to Specify"
    },
    "t": "c"
   },
   "TT Vaccine n": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "TT vaccine ref": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Temperature measured in (°C) or (°F)?": {
    "codes": {
     "°c": "1",
     "°f": "2"
    },
    "names": {
     "1": "°C",
     "2": "°F"
    },
    "t": "c"
   },
   "Third Reason for Admission": {
    "codes": {
     "\"birth asphyxia\"/ birth injury (neonatal working diagnosis)": "2",
     "congenital malformation (neonatal working diagnosis)": "1",
     "convulsions (danger signs)": "6",
     "cord red/sticky (danger signs)": "12",
     "jaundice (danger signs)": "9",
     "large baby (neonatal reasons)": "4",
     "not feeding/failure to suck (danger signs)": "13",
     "other (maternal reasons)": "22",
     "other (none of the above) - specify": "16",
     "pallor/severe anaemia (danger signs)": "11",
     "prom and maternal fever (maternal reasons)": "21",
     "respiratory distress/difficulty in breathing (danger signs)": "5",
     "small baby / preterm / low birthweight (neonatal working diagnosis)": "3",
     "suspected infection - sepsis/meningitis (neonatal working diagnosis)": "19",
     "temperature too high (danger signs)": "7",
     "temperature too low (danger signs)": "8",
     "tetanus (neonatal working diagnosis)": "20",
     "vomiting (danger signs)": "10"
    },
    "names": {
     "1": "Congenital Malformation (Neonatal working diagnosis)",
     "10": "Vomiting (Danger signs)",
     "11": "Pallor/Severe Anaemia (Danger signs)",
     "12": "Cord red/sticky (Danger signs)",
     "13": "Not feeding/Failure to suck (Danger signs)",
     "16": "Other (None of the above) - Specify",
     "19": "Suspected Infection - sepsis/meningitis (Neonatal working diagnosis)",
     "2": "\"Birth asphyxia\"/ Birth Injury (Neonatal working diagnosis)",
     "20": "Tetanus (Neonatal working diagnosis)",
     "21": "PROM and Maternal Fever (Maternal reasons)",
     "22": "Other (Maternal reasons)",
     "3": "Small Baby / Preterm / Low Birthweight (Neonatal working diagnosis)",
     "4": "Large Baby (Neonatal reasons)",
     "5": "Respiratory Distress/Difficulty in Breathing (Danger signs)",
     "6": "Convulsions (Danger signs)",
     "7": "Temperature too high (Danger signs)",
     "8": "Temperature too low (Danger signs)",
     "9": "Jaundice (Danger signs)"
    },
    "t": "c"
   },
   "Thrombosis Observed": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Transfusion given?": {
    "codes": {
     "no": "0",
     "yes - blood transfusion": "1",
     "yes - exchange blood transfusion": "2"
    },
    "names": {
     "0": "No",
     "1": "Yes - Blood transfusion",
     "2": "Yes - Exchange blood transfusion"
    },
    "t": "c"
   },
   "Twin": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Type of Diabetes": {
    "codes": {
     "pre-existing": "2",
     "pregnancy-induced": "1"
    },
    "names": {
     "1": "Pregnancy-induced",
     "2": "Pre-existing"
    },
    "t": "c"
   },
   "Type of feeding": {
    "codes": {
     "exclusive breast milk": "3",
     "formula": "4",
     "maintenance fluid": "5",
     "npo": "1",
     "open drainage": "2",
     "trophic": "6"
    },
    "names": {
     "1": "NPO",
     "2": "Open drainage",
     "3": "Exclusive Breast milk",
     "4": "Formula",
     "5": "Maintenance fluid",
     "6": "Trophic"
    },
    "t": "m"
   },
   "Urinalysis": {
    "codes": {
     "nonrevealing": "0",
     "positive findings": "1"
    },
    "names": {
     "0": "Nonrevealing",
     "1": "Positive findings"
    },
    "t": "c"
   },
   "Urine": {
    "codes": {
     "not pass": "2",
     "pass": "1"
    },
    "names": {
     "1": "pass",
     "2": "not pass"
    },
    "t": "c"
   },
   "Uterine Contractions in 10 min": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "VDRL n": {
    "codes": {
     "negative": "2",
     "not done": "3",
     "positive": "1",
     "unknown": "4"
    },
    "names": {
     "1": "Positive",
     "2": "Negative",
     "3": "Not Done",
     "4": "Unknown"
    },
    "t": "c"
   },
   "VDRL ref": {
    "codes": {
     "negative": "2",
     "not done": "3",
     "positive": "1"
    },
    "names": {
     "1": "Positive",
     "2": "Negative",
     "3": "Not Done"
    },
    "t": "c"
   },
   "Vomiting": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Vomiting kmc f": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Was the patient given a follow-up appointment": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "What method was used to measure gestational age": {
    "codes": {
     "early ultrasound (conducted in 1st trimester)": "1",
     "fundal height": "4",
     "late ultrasound (conducted in 2nd or 3rd trimester)": "2",
     "lmp": "5",
     "postnatal clinical gestational assessment": "3"
    },
    "names": {
     "1": "Early ultrasound (conducted in 1st Trimester)",
     "2": "Late ultrasound (conducted in 2nd or 3rd Trimester)",
     "3": "Postnatal clinical gestational assessment",
     "4": "Fundal height",
     "5": "LMP"
    },
    "t": "c"
   },
   "What units is blood sugar measured in": {
    "codes": {
     "mg/dl": "2",
     "mmol/l": "1"
    },
    "names": {
     "1": "mmol/L",
     "2": "mg/dL"
    },
    "t": "c"
   },
   "birth outcome": {
    "codes": {
     "alive": "1",
     "stillbirth": "2"
    },
    "names": {
     "1": "Alive",
     "2": "Stillbirth"
    },
    "t": "c"
   },
   "birth outcome newborn 2": {
    "codes": {
     "alive": "1",
     "stillbirth": "2"
    },
    "names": {
     "1": "Alive",
     "2": "Stillbirth"
    },
    "t": "c"
   },
   "birth outcome newborn 3": {
    "codes": {
     "alive": "1",
     "stillbirth": "2"
    },
    "names": {
     "1": "Alive",
     "2": "Stillbirth"
    },
    "t": "c"
   },
   "birth outcome newborn 4": {
    "codes": {
     "alive": "1",
     "stillbirth": "2"
    },
    "names": {
     "1": "Alive",
     "2": "Stillbirth"
    },
    "t": "c"
   },
   "weight (Change)": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   }
  };
  function nm(x) {
    var r = [];
    if (x === null || x === undefined || x === '') return r;
    (Array.isArray(x) ? x : [x]).forEach(function (y) {
      if (y === null || y === undefined) return;
      if (typeof y === 'object') { var n = (y.name && y.name.name) || y.name || y.displayString || y.shortName || (y.concept && y.concept.name); y = (n && typeof n === 'object') ? n.name : n; }
      if (y !== undefined && y !== null && String(y) !== '') r.push(String(y).trim().toLowerCase());
    });
    return r;
  }
  // value of a concept as DHIS2 would see it: option code (or name when byName), 'true'/'false', number or text
  function gv(f, k, byName) {
    var m = C[k] || { t: 't' }, x = f[k];
    if (m.t === 'c' || m.t === 'm') {
      var out = nm(x).map(function (n) { var code = m.codes.hasOwnProperty(n) ? m.codes[n] : n; return byName ? ((m.names && m.names.hasOwnProperty(code)) ? m.names[code] : n) : code; });
      return m.t === 'c' ? (out[0] || '') : out.join(',');
    }
    if (m.t === 'b') { var s = nm(x)[0]; if (x === true || s === 'true' || s === 'yes') return 'true'; if (x === false || s === 'false' || s === 'no') return 'false'; return ''; }
    if (m.t === 'n') return (x === null || x === undefined || x === '') ? '' : Number(x);
    return (x === null || x === undefined) ? '' : String(x);
  }
  function hv(x) { return x !== '' && x !== null && x !== undefined; }
  function vp(x, p) { try { return new RegExp('^(?:' + p + ')$').test(String(x === null || x === undefined ? '' : x)); } catch (e) { return false; } }
  var _rf = function (fn) { return fn; };
  function ap(c, fn, f, name, pred) { if (!f || !Object.prototype.hasOwnProperty.call(f, name)) return; if (pred(f, _rf(fn))) { c.hide.push(name); } else { c.show.push(name); } }
  function ne(c, f, k) { var vals = nm(f && f[k]); if (!vals.length) return; var u = {}, cnt = 0, hn = false; for (var i = 0; i < vals.length; i++) { var v = vals[i]; if (!u[v]) { u[v] = true; cnt++; if (/^none\.*$/.test(v)) hn = true; } } if (hn && cnt > 1) c.error = "None can't be selected with other options"; }
  var P = {};
  P["Abdomen n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b6\\b.*")); };
  P["ALP inv n"] = function (f, fn) { return (!vp(gv(f,"Liver function n"),".*\\b1\\b.*")); };
  P["ALP"] = function (f, fn) { return (!vp(gv(f,"Liver function test"),".*\\b3\\b.*")) || ((vp(gv(f,"Liver function test"),".*\\b0\\b.*")) && (vp(gv(f,"Liver function test"),".*\\b1\\b.*") || vp(gv(f,"Liver function test"),".*\\b2\\b.*") || vp(gv(f,"Liver function test"),".*\\b3\\b.*"))); };
  P["ALT n"] = function (f, fn) { return (!vp(gv(f,"Liver function n"),".*\\b5\\b.*")); };
  P["ALT"] = function (f, fn) { return (!vp(gv(f,"Liver function test"),".*\\b2\\b.*")) || ((vp(gv(f,"Liver function test"),".*\\b0\\b.*")) && (vp(gv(f,"Liver function test"),".*\\b1\\b.*") || vp(gv(f,"Liver function test"),".*\\b2\\b.*") || vp(gv(f,"Liver function test"),".*\\b3\\b.*"))); };
  P["amenorrheic for how many months"] = function (f, fn) { return (gv(f,"LNMP known n")!="0"); };
  P["Time of Amikacin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b3\\b.*")); };
  P["Date of Amikacin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b3\\b.*")); };
  P["Date of Amoxicillin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b11\\b.*")); };
  P["Time of Amoxicillin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b11\\b.*")); };
  P["Date of Ampicillin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b10\\b.*")); };
  P["Time of Ampicillin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b10\\b.*")); };
  P["ANC inv n"] = function (f, fn) { return (!vp(gv(f,"CBC n"),".*\\b5\\b.*")); };
  P["Place of ANC Visit"] = function (f, fn) { return (gv(f,"ANC Contact")!="1"); };
  P["Number of ANC contacts"] = function (f, fn) { return (gv(f,"ANC Contact")!="1"); };
  P["Provisions at the ANC"] = function (f, fn) { return (gv(f,"ANC Contact")!="1"); };
  P["place of ANC follow up ref"] = function (f, fn) { return (gv(f,"ANC Visit ref")!="1"); };
  P["Cefotaxime?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Levofloxacin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Metronidazole?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Piperazine?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Ceftazidime?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Other(1)"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Benzathine Penicillin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Flucloxacillin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Amoxycillin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Ceftriaxone?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Crystalline Penicillin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Other(3)"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Vancomycin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Other(4)"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Gentamicin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Other(2)"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Ampicillin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Meropenem?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Amikacin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Clindamycin?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Other(5)"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done")!="1"); };
  P["Metronidazole CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Cefotaxime CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Levofloxacin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Flucloxacillin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Clindamycin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Other(5) CSF"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Other(3) CSF"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Other(2) CSF"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Piperazine CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Ceftriaxone CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Amikacin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Other(4) CSF"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Meropenem CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Amoxycillin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Crystalline Penicillin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Vancomycin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Other(1) CSF"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Benzathine Penicillin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Ampicillin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Gentamicin CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Ceftazidime CSF?"] = function (f, fn) { return (gv(f,"If culture positive - is antibiotic susceptibility testing done CSF")!="1"); };
  P["Anticonvulsants administered?"] = function (f, fn) { return (gv(f,"Does the baby have seizures?")!="1"); };
  P["if Unknown"] = function (f, fn) { return (gv(f,"APGAR score known")!="0"); };
  P["Apgar Score 1st min"] = function (f, fn) { if (fn === "NICU Admission Careform") return (gv(f,"APGAR score known")!="1"); return false; };
  P["Apgar Score 5th min"] = function (f, fn) { if (fn === "NICU Admission Careform") return (gv(f,"APGAR score known")!="1"); return false; };
  P["Apgar Score 10th min"] = function (f, fn) { if (fn === "NICU Admission Careform") return (gv(f,"APGAR score known")!="1"); return false; };
  P["If yes - Apnea Prevention/Treatment Administered"] = function (f, fn) { return (gv(f,"Apnea Prevention/Treatment")!="1"); };
  P["Appointment date"] = function (f, fn) { return (gv(f,"Was the patient given a follow-up appointment")!="1"); };
  P["Place of follow up"] = function (f, fn) { return (gv(f,"Was the patient given a follow-up appointment")!="1"); };
  P["Reason for follow up"] = function (f, fn) { return (gv(f,"Was the patient given a follow-up appointment")!="1"); };
  P["ARV Rx for Mother (By type) pp"] = function (f, fn) { return (gv(f,"HIV Test Result pp")!="1"); };
  P["ARV Rx for Newborn (By type) pp"] = function (f, fn) { return (gv(f,"HIV Test Result pp")!="1"); };
  P["Asphyxia stage"] = function (f, fn) { return (gv(f,"Asphyxia")!="1"); };
  P["AST n"] = function (f, fn) { return (!vp(gv(f,"Liver function n"),".*\\b6\\b.*")); };
  P["AST"] = function (f, fn) { return (!vp(gv(f,"Liver function test"),".*\\b1\\b.*")) || ((vp(gv(f,"Liver function test"),".*\\b0\\b.*")) && (vp(gv(f,"Liver function test"),".*\\b1\\b.*") || vp(gv(f,"Liver function test"),".*\\b2\\b.*") || vp(gv(f,"Liver function test"),".*\\b3\\b.*"))); };
  P["Baby Hospital ID Number:"] = function (f, fn) { return (!vp(gv(f,"Baby Hospital ID / Registration Number available?"),".*\\b1\\b.*")); };
  P["Time of Benzathine Penicillin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b1\\b.*")); };
  P["Date of Benzathine Penicillin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b1\\b.*")); };
  P["bilirubin value (mg/dL)"] = function (f, fn) { return (gv(f,"Bilirubin tested?")!="1"); };
  P["How is bilirubin measured"] = function (f, fn) { return (gv(f,"Bilirubin tested?")!="1"); };
  P["Blood film"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b7\\b.*")); };
  P["RH ref"] = function (f, fn) { return (gv(f,"Blood group done ref")!="1"); };
  P["Blood sugar concentration on admission (mg/dL):"] = function (f, fn) { return (gv(f,"What units is blood sugar measured in")!="2"); };
  P["Blood sugar concentration on admission (mmol/L):"] = function (f, fn) { return (gv(f,"What units is blood sugar measured in")!="1"); };
  P["What units is blood sugar measured in"] = function (f, fn) { return (gv(f,"Blood sugar on admission known?")!="1"); };
  P["BUN"] = function (f, fn) { return (!vp(gv(f,"Renal Function test"),".*\\b2\\b.*")) || ((vp(gv(f,"Renal Function test"),".*\\b0\\b.*")) && (vp(gv(f,"Renal Function test"),".*\\b1\\b.*") || vp(gv(f,"Renal Function test"),".*\\b2\\b.*"))); };
  P["BUN inv n"] = function (f, fn) { return (!vp(gv(f,"Renal function n"),".*\\b1\\b.*")); };
  P["Ca inv n"] = function (f, fn) { return (!vp(gv(f,"Serum electrolyte"),".*\\b3\\b.*")); };
  P["WBC"] = function (f, fn) { return ((vp(gv(f,"CBC"),".*\\b0\\b.*")) && (vp(gv(f,"CBC"),".*\\b1\\b.*") || vp(gv(f,"CBC"),".*\\b2\\b.*") || vp(gv(f,"CBC"),".*\\b3\\b.*") || vp(gv(f,"CBC"),".*\\b4\\b.*"))) || (!vp(gv(f,"CBC"),".*\\b1\\b.*")); };
  P["Hemoglobin"] = function (f, fn) { return ((vp(gv(f,"CBC"),".*\\b0\\b.*")) && (vp(gv(f,"CBC"),".*\\b1\\b.*") || vp(gv(f,"CBC"),".*\\b2\\b.*") || vp(gv(f,"CBC"),".*\\b3\\b.*") || vp(gv(f,"CBC"),".*\\b4\\b.*"))) || (!vp(gv(f,"CBC"),".*\\b3\\b.*")); };
  P["Platelet"] = function (f, fn) { return ((vp(gv(f,"CBC"),".*\\b0\\b.*")) && (vp(gv(f,"CBC"),".*\\b1\\b.*") || vp(gv(f,"CBC"),".*\\b2\\b.*") || vp(gv(f,"CBC"),".*\\b3\\b.*") || vp(gv(f,"CBC"),".*\\b4\\b.*"))) || (!vp(gv(f,"CBC"),".*\\b4\\b.*")); };
  P["Granulocyte"] = function (f, fn) { return ((vp(gv(f,"CBC"),".*\\b0\\b.*")) && (vp(gv(f,"CBC"),".*\\b1\\b.*") || vp(gv(f,"CBC"),".*\\b2\\b.*") || vp(gv(f,"CBC"),".*\\b3\\b.*") || vp(gv(f,"CBC"),".*\\b4\\b.*"))) || (!vp(gv(f,"CBC"),".*\\b2\\b.*")); };
  P["Time of Cefalexin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b19\\b.*")); };
  P["Date of Cefalexin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b19\\b.*")); };
  P["Date of Cefixime administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b20\\b.*")); };
  P["Time of Cefixime administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b20\\b.*")); };
  P["Date of Cefotaxime administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b15\\b.*")); };
  P["Time of Cefotaxime administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b15\\b.*")); };
  P["Date of Ceftazidime administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b5\\b.*")); };
  P["Time of Ceftazidime administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b5\\b.*")); };
  P["Date of Ceftriaxone administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b4\\b.*")); };
  P["Time of Ceftriaxone administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b4\\b.*")); };
  P["CENTRAL NERVOUS SYSTEM"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b10\\b.*")); };
  P["CHEST n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b4\\b.*")); };
  P["Time of Ciprofloxacin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b18\\b.*")); };
  P["Date of Ciprofloxacin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b18\\b.*")); };
  P["Time of Clindamycin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b9\\b.*")); };
  P["Date of Clindamycin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b9\\b.*")); };
  P["Date of Cloxacillin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b17\\b.*")); };
  P["Time of Cloxacillin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b17\\b.*")); };
  P["Cl inv n"] = function (f, fn) { return (!vp(gv(f,"Serum electrolyte"),".*\\b4\\b.*")); };
  P["PTT"] = function (f, fn) { return ((vp(gv(f,"Coagulation profile"),".*\\b0\\b.*")) && (vp(gv(f,"Coagulation profile"),".*\\b1\\b.*") || vp(gv(f,"Coagulation profile"),".*\\b2\\b.*") || vp(gv(f,"Coagulation profile"),".*\\b3\\b.*"))) || (!vp(gv(f,"Coagulation profile"),".*\\b2\\b.*")); };
  P["INR"] = function (f, fn) { return ((vp(gv(f,"Coagulation profile"),".*\\b0\\b.*")) && (vp(gv(f,"Coagulation profile"),".*\\b1\\b.*") || vp(gv(f,"Coagulation profile"),".*\\b2\\b.*") || vp(gv(f,"Coagulation profile"),".*\\b3\\b.*"))) || (!vp(gv(f,"Coagulation profile"),".*\\b3\\b.*")); };
  P["PT"] = function (f, fn) { return ((vp(gv(f,"Coagulation profile"),".*\\b0\\b.*")) && (vp(gv(f,"Coagulation profile"),".*\\b1\\b.*") || vp(gv(f,"Coagulation profile"),".*\\b2\\b.*") || vp(gv(f,"Coagulation profile"),".*\\b3\\b.*"))) || (!vp(gv(f,"Coagulation profile"),".*\\b1\\b.*")); };
  P["Co-existing Medical Complications Others Specify"] = function (f, fn) { return (!vp(gv(f,"Co-existing Medical Complications"),".*\\b10\\b.*")) || ((vp(gv(f,"Co-existing Medical Complications"),".*\\b0\\b.*")) && (vp(gv(f,"Co-existing Medical Complications"),".*\\b1\\b.*") ||
vp(gv(f,"Co-existing Medical Complications"),".*\\b2\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b3\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b4\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b5\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b6\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b7\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b8\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b9\\b.*") || vp(gv(f,"Co-existing Medical Complications"),".*\\b10\\b.*"))); };
  P["Sub-Categories of Congenital Malformations(secondary):"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="1"); };
  P["Why CPAP stopped"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["CPAP Start Time"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["CPAP End Date"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["Oxygen saturation (%) level that led to the use of CPAP"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["Does CPAP require electrical power"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["DLT or NLT cpap end time"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["CPAP Start Date"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["DLT or NLT cpap start time"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["CPAP End Time"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["Type of CPAP machine used"] = function (f, fn) { return (gv(f,"CPAP Administered")!="1"); };
  P["Creatinine"] = function (f, fn) { return (!vp(gv(f,"Renal Function test"),".*\\b1\\b.*")) || ((vp(gv(f,"Renal Function test"),".*\\b0\\b.*")) && (vp(gv(f,"Renal Function test"),".*\\b1\\b.*") || vp(gv(f,"Renal Function test"),".*\\b2\\b.*"))); };
  P["CR inv n"] = function (f, fn) { return (!vp(gv(f,"Renal function n"),".*\\b2\\b.*")); };
  P["Date of Crystalline Penicillin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b14\\b.*")); };
  P["Time of Crystalline Penicillin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b14\\b.*")); };
  P["last culture date"] = function (f, fn) { if (fn === "NICU Progress Care Form") return (gv(f,"Culture done")!="1"); return false; };
  P["sensitivity"] = function (f, fn) { if (fn === "NICU Progress Care Form") return (gv(f,"Culture done")!="1"); return false; };
  P["culture growth"] = function (f, fn) { return (gv(f,"Culture done")!="1"); };
  P["Culture Positive Organism (Blood)"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="2"); };
  P["If culture positive - is antibiotic susceptibility testing done"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="2"); };
  P["Are multiple microorganisms cultured from the same blood culture sample?"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="2"); };
  P["Are multiple microorganisms cultured from the same CSF culture sample?"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="2"); };
  P["If culture positive - is antibiotic susceptibility testing done CSF"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="2"); };
  P["Culture Positive Organism (CSF)"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="2"); };
  P["Culture Positive Organism(secondary):"] = function (f, fn) { return (gv(f,"Sub-Categories of Infection(secondary):")!="2" && gv(f,"Sub-Categories of Infection(secondary):")!="4"); };
  P["CVS adm n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b5\\b.*")); };
  P["Time blood culture result received"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="1" && gv(f,"Blood culture for suspected sepsis")!="2"); };
  P["Date blood culture result received"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="1" && gv(f,"Blood culture for suspected sepsis")!="2"); };
  P["Date CSF culture result received"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="1" && gv(f,"CSF culture for suspected meningitis")!="2"); };
  P["Time CSF culture result received"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="1" && gv(f,"CSF culture for suspected meningitis")!="2"); };
  P["Date of blood collection for the blood culture"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="1" && gv(f,"Blood culture for suspected sepsis")!="2" && gv(f,"Blood culture for suspected sepsis")!="3"); };
  P["Time of blood collection:"] = function (f, fn) { return (gv(f,"Blood culture for suspected sepsis")!="1" && gv(f,"Blood culture for suspected sepsis")!="2" && gv(f,"Blood culture for suspected sepsis")!="3"); };
  P["If Yes, Time of initiation of breast milk feeding?"] = function (f, fn) { return (gv(f,"Did breast milk feeding initiated? (either directly from the breast or indirectly expressed breast milk)")!="1"); };
  P["If Yes, Date of initiation of breast milk feeding?"] = function (f, fn) { return (gv(f,"Did breast milk feeding initiated? (either directly from the breast or indirectly expressed breast milk)")!="1"); };
  P["DLT or NLT breast milk feed initiation time"] = function (f, fn) { return (gv(f,"Did breast milk feeding initiated? (either directly from the breast or indirectly expressed breast milk)")!="1"); };
  P["Date CSF collection for the CSF culture"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="1" && gv(f,"CSF culture for suspected meningitis")!="2" && gv(f,"CSF culture for suspected meningitis")!="3"); };
  P["Time of CSF collection:"] = function (f, fn) { return (gv(f,"CSF culture for suspected meningitis")!="1" && gv(f,"CSF culture for suspected meningitis")!="2" && gv(f,"CSF culture for suspected meningitis")!="3"); };
  P["If Yes, Date of initiation of direct breasfeeding (with or without breastmilk feeding)?"] = function (f, fn) { return (gv(f,"Did direct breast feeding initiated? (put the baby on the chest of the mother with or without breastmilk feeding)")!="1"); };
  P["DLT or NLTdirect breast feeding initiation time"] = function (f, fn) { return (gv(f,"Did direct breast feeding initiated? (put the baby on the chest of the mother with or without breastmilk feeding)")!="1"); };
  P["If Yes, Time of initiation of direct breasfeeding (with or without breastmilk feeding)?"] = function (f, fn) { return (gv(f,"Did direct breast feeding initiated? (put the baby on the chest of the mother with or without breastmilk feeding)")!="1"); };
  P["Day of Maternal Date of Birth (DOB):"] = function (f, fn) { return (gv(f,"Maternal date of birth (DOB) information")!="1"); };
  P["Days:"] = function (f, fn) { return (gv(f,"Gestational Age format")!="4" && gv(f,"Gestational Age format")!="5"); };
  P["Indication n"] = function (f, fn) { return (gv(f,"Delivery n")!="2" && gv(f,"Delivery n")!="3" && gv(f,"Delivery n")!="4" && gv(f,"Delivery n")!="5"); };
  P["Direct Bilirubin inv n"] = function (f, fn) { return (!vp(gv(f,"Liver function n"),".*\\b2\\b.*")); };
  P["Discharge Outcome n"] = function (f, fn) { return (gv(f,"Newborn status at discharge n")!="1"); };
  P["Dysmorphic feature"] = function (f, fn) { return (gv(f,"Dysmorphysim")!="1"); };
  P["Episiothomy"] = function (f, fn) { return (gv(f,"Mode of delivery")!="1"); };
  P["LNMP uts ref"] = function (f, fn) { return (gv(f,"Estimated by: Obstetric Ultrasound ref")!="1"); };
  P["If Obstetric Ultrasound, done at ref"] = function (f, fn) { return (gv(f,"Estimated by: Obstetric Ultrasound ref")!="1"); };
  P["Fetal distress"] = function (f, fn) { return (gv(f,"Indication")!="1"); };
  P["Time of Flucloxacillin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b12\\b.*")); };
  P["Date of Flucloxacillin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b12\\b.*")); };
  P["If full name available - full species/genus of microorganism(secondary):"] = function (f, fn) { return (gv(f,"Culture Positive Organism(secondary):")!="2" && gv(f,"Culture Positive Organism(secondary):")!="3" && gv(f,"Culture Positive Organism(secondary):")!="5" && gv(f,"Culture Positive Organism(secondary):")!="7" && gv(f,"Culture Positive Organism(secondary):")!="8" && gv(f,"Culture Positive Organism(secondary):")!="9"); };
  P["If yes - please specify the full name of the other isolated microorganism(s)?"] = function (f, fn) { return (gv(f,"Are multiple microorganisms cultured from the same blood culture sample?")!="1"); };
  P["If full name available - full species/genus of microorganism:"] = function (f, fn) { return (gv(f,"Culture Positive Organism (Blood)")!="2" && gv(f,"Culture Positive Organism (Blood)")!="3" && gv(f,"Culture Positive Organism (Blood)")!="5" && gv(f,"Culture Positive Organism (Blood)")!="7" && gv(f,"Culture Positive Organism (Blood)")!="8" && gv(f,"Culture Positive Organism (Blood)")!="9" ); };
  P["If full name available - full species/genus of microorganism CSF:"] = function (f, fn) { return (gv(f,"Culture Positive Organism (CSF)")!="2" && gv(f,"Culture Positive Organism (CSF)")!="3" && gv(f,"Culture Positive Organism (CSF)")!="5" && gv(f,"Culture Positive Organism (CSF)")!="7" && gv(f,"Culture Positive Organism (CSF)")!="8" && gv(f,"Culture Positive Organism (CSF)")!="9" ); };
  P["GENITALIA n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b7\\b.*")); };
  P["Time of Gentamicin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b2\\b.*")); };
  P["Date of Gentamicin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b2\\b.*")); };
  P["Gestational Age format"] = function (f, fn) { return (gv(f,"Gestational Age")!="1"); };
  P["Number of Operative vaginal delivery"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["History of Ectopic Pregnancy"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["Parity"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["Number of cesarean delivery"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["History of GTD"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["Number of SVD"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["History of Abortion"] = function (f, fn) { return (gv(f,"Gravida")==1); };
  P["HBsAg"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b2\\b.*")); };
  P["HCT inv n"] = function (f, fn) { return (!vp(gv(f,"CBC n"),".*\\b3\\b.*")); };
  P["HEENT n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b1\\b.*")); };
  P["Hg inv n"] = function (f, fn) { return (!vp(gv(f,"CBC n"),".*\\b2\\b.*")); };
  P["Number of Previous Abortions"] = function (f, fn) { return (gv(f,"History of Abortion")!="1"); };
  P["Induced"] = function (f, fn) { return (gv(f,"History of Abortion")!="1"); };
  P["Spontaneous"] = function (f, fn) { return (gv(f,"History of Abortion")!="1"); };
  P["ARV Px for Newborn"] = function (f, fn) { return (gv(f,"HIV Result")!="1"); };
  P["ARV Rx for Mother"] = function (f, fn) { return (gv(f,"HIV Result")!="1"); };
  P["HIV Result"] = function (f, fn) { return (gv(f,"HIV Testing Accepted")!="1"); };
  P["HIV Test Result pp"] = function (f, fn) { return (gv(f,"HIV Tested pp")!="1"); };
  P["If No, amount apparently missing"] = function (f, fn) { return (gv(f,"Placenta Complete")!="0"); };
  P["If outborn - where?"] = function (f, fn) { return (gv(f,"Place of delivery")!="2"); };
  P["If Yes, approximate area affected"] = function (f, fn) { return (gv(f,"Adherent Clot")!="1"); };
  P["If yes, specify facility or service"] = function (f, fn) { return (gv(f,"Mother and newborn referred for care/support")!="1"); };
  P["If Yes Thrombosis, describe"] = function (f, fn) { return (gv(f,"Thrombosis Observed")!="1"); };
  P["Indication"] = function (f, fn) { return (gv(f,"Mode of delivery")!="3" && gv(f,"Mode of delivery")!="4"); };
  P["Indication other"] = function (f, fn) { return (gv(f,"Indication")!="5"); };
  P["Indirect Bilirubin inv n"] = function (f, fn) { return (!vp(gv(f,"Liver function n"),".*\\b3\\b.*")); };
  P["Sub-Categories of Infection(secondary):"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="3"); };
  P["If infection - is it hospital-acquired(secondary)?"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="3"); };
  P["Instrument Used"] = function (f, fn) { return (gv(f,"Instrumental delivery")!="1" || !hv(gv(f,"Instrumental delivery"))); };
  P["Prerequisite during application"] = function (f, fn) { return (gv(f,"Instrumental delivery")!="1" || !hv(gv(f,"Instrumental delivery"))); };
  P["Delivery Details"] = function (f, fn) { if (fn === "Instrumental Delivery form") return (gv(f,"Instrumental delivery")!="1" || !hv(gv(f,"Instrumental delivery"))); return false; };
  P["Newborn Complications"] = function (f, fn) { return (gv(f,"Instrumental delivery")!="1" || !hv(gv(f,"Instrumental delivery"))); };
  P["Instrumental Delivery Outcome"] = function (f, fn) { return (gv(f,"Instrumental delivery")!="1" || !hv(gv(f,"Instrumental delivery"))); };
  P["INTEGUMENTARY SYSTEM n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b8\\b.*")); };
  P["Sub-Categories of Intrapartum-Related(secondary):"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="4"); };
  P["IV Fluids End date"] = function (f, fn) { return (gv(f,"IV fluids administered?")!="1"); };
  P["IV Fluids Start date"] = function (f, fn) { return (gv(f,"IV fluids administered?")!="1"); };
  P["Sub-Categories of Jaundice (Pathological)(secondary):"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="5"); };
  P["Who is doing KMC(Mother/Surrogate)"] = function (f, fn) { return (gv(f,"Kmc done")!="1"); };
  P["Hrs on KMC"] = function (f, fn) { return (gv(f,"Kmc done")!="1"); };
  P["K inv n"] = function (f, fn) { return (!vp(gv(f,"Serum electrolyte"),".*\\b1\\b.*")); };
  P["LDH"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b5\\b.*")); };
  P["Level of jaundice"] = function (f, fn) { return (gv(f,"Jaundice")!="1"); };
  P["Date of Levofloxacin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b16\\b.*")); };
  P["Time of Levofloxacin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b16\\b.*")); };
  P["LGS n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b3\\b.*")); };
  P["LNMP Date"] = function (f, fn) { return (gv(f,"LNMP known")!="1"); };
  P["LNMP n"] = function (f, fn) { return (gv(f,"LNMP known n")!="1"); };
  P["Maintenance dose mgso4"] = function (f, fn) { return (gv(f,"Drug type mgso4")!="2" && gv(f,"Drug type mgso4")!="3" && gv(f,"Drug type mgso4")!="4"); };
  P["Mechanical Ventilation Start Date"] = function (f, fn) { return (gv(f,"Does the infant receive mechanical ventilation?")!="1"); };
  P["Mechanical Ventilation Start Time"] = function (f, fn) { return (gv(f,"Does the infant receive mechanical ventilation?")!="1"); };
  P["Mechanical Ventilation End Time"] = function (f, fn) { return (gv(f,"Does the infant receive mechanical ventilation?")!="1"); };
  P["Oxygen saturation (%) level that led to the use of mechanical ventilation"] = function (f, fn) { return (gv(f,"Does the infant receive mechanical ventilation?")!="1"); };
  P["Mechanical Ventilation End Date"] = function (f, fn) { return (gv(f,"Does the infant receive mechanical ventilation?")!="1"); };
  P["Meconium"] = function (f, fn) { return (gv(f,"Raptured")!="4"); };
  P["Date of Meropenem administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b13\\b.*")); };
  P["Time of Meropenem administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b13\\b.*")); };
  P["Is the method used to calculate gestational age known?"] = function (f, fn) { return (!hv("Gestational_age")); };
  P["Date of Metronidazole administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b7\\b.*")); };
  P["Time of Metronidazole administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b7\\b.*")); };
  P["ml/kg/day"] = function (f, fn) { return (gv(f,"IVF received")!="1"); };
  P["Month of Maternal Date of Birth (DOB):"] = function (f, fn) { return (gv(f,"Maternal date of birth (DOB) information")!="1" && gv(f,"Maternal date of birth (DOB) information")!="2"); };
  P["Months:"] = function (f, fn) { return (gv(f,"Gestational Age format")!="2" && gv(f,"Gestational Age format")!="3" && gv(f,"Gestational Age format")!="4"); };
  P["Infant prophylaxis started ref"] = function (f, fn) { return (gv(f,"Mother PICT ref")!="1"); };
  P["ARV drugs ref"] = function (f, fn) { return (gv(f,"Mother PICT ref")!="1"); };
  P["Viral load/date ref"] = function (f, fn) { return (gv(f,"Mother PICT ref")!="1"); };
  P["CD4/date ref"] = function (f, fn) { return (gv(f,"Mother PICT ref")!="1"); };
  P["If yes, on HAART ref"] = function (f, fn) { return (gv(f,"Mother PICT ref")!="1"); };
  P["If multiple - order this newborn was delivered?"] = function (f, fn) { return (gv(f,"Is the newborn from a singleton delivery")!="0"); };
  P["Multiple Births:"] = function (f, fn) { return (gv(f,"Is the newborn from a singleton delivery")!="0"); };
  P["MUSCULOSKELETAL SYSTEM"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b9\\b.*")); };
  P["Na inv n"] = function (f, fn) { return (!vp(gv(f,"Serum electrolyte"),".*\\b2\\b.*")); };
  P["Number of ANC visits n"] = function (f, fn) { return (gv(f,"ANC visit")!="1"); };
  P["Place of ANC follow up"] = function (f, fn) { return (gv(f,"ANC visit")!="1"); };
  P["Sensitivity n"] = function (f, fn) { return (gv(f,"Blood culture")!="1"); };
  P["Organism n"] = function (f, fn) { return (gv(f,"Blood culture")!="1"); };
  P["HIV Treatment for Mother:"] = function (f, fn) { return (gv(f,"Mother HIV status n")!="2"); };
  P["HIV Treatment for Baby:"] = function (f, fn) { return (gv(f,"Mother HIV status n")!="2"); };
  P["on HAART"] = function (f, fn) { return (gv(f,"Mother HIV status n")!="2"); };
  P["Infant given prophylaxis"] = function (f, fn) { return (gv(f,"Mother HIV status n")!="2"); };
  P["Specify Other medication n"] = function (f, fn) { return ((vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b0\\b.*")) && (vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b1\\b.*") || vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b2\\b.*") || vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b3\\b.*") || vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b4\\b.*") || vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b5\\b.*"))) || (!vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b5\\b.*")) || (!vp(gv(f,"Maternal medication during pregnancy and labor"),".*\\b5\\b.*")); };
  P["Epinephrine doses"] = function (f, fn) { return (gv(f,"Neonatal resuscitation done")!="1"); };
  P["If done tick what was done"] = function (f, fn) { return (gv(f,"Neonatal resuscitation done")!="1"); };
  P["Chest compression"] = function (f, fn) { return (gv(f,"Neonatal resuscitation done")!="1"); };
  P["Duration of resuscitation"] = function (f, fn) { return (gv(f,"Neonatal resuscitation done")!="1"); };
  P["Fluid administered"] = function (f, fn) { return (gv(f,"Neonatal resuscitation done")!="1"); };
  P["Bag and Mask"] = function (f, fn) { return (gv(f,"Neonatal resuscitation done")!="1"); };
  P["If Resuscitated, tick what was done"] = function (f, fn) { return (gv(f,"Resuscitation in delivery room")!="1"); };
  P["Other danger sign"] = function (f, fn) { return (!vp(gv(f,"Danger sign present"),".*\\b5\\b.*")); };
  P["Specify other sign of respiratiory distress n"] = function (f, fn) { return (!vp(gv(f,"Sign of respiratory distress"),".*\\b4\\b.*")); };
  P["Stool color"] = function (f, fn) { return (gv(f,"Stool kmc f")!="1"); };
  P["number of tt doses"] = function (f, fn) { return (gv(f,"TT Vaccine n")!="1"); };
  P["If yes, number of doses ref"] = function (f, fn) { return (gv(f,"TT vaccine ref")!="1"); };
  P["Treatment"] = function (f, fn) { return (gv(f,"VDRL n")!="1"); };
  P["If present frequency"] = function (f, fn) { return (gv(f,"Vomiting kmc f")!="1"); };
  P["Changed weight"] = function (f, fn) { return (gv(f,"weight (Change)")!="1"); };
  P["NECK n"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\b2\\b.*")); };
  P["Obstetric complications Others"] = function (f, fn) { return ((vp(gv(f,"Obstetric complications"),".*\\b0\\b.*")) && (vp(gv(f,"Obstetric complications"),".*\\b1\\b.*") || vp(gv(f,"Obstetric complications"),".*\\b2\\b.*") || vp(gv(f,"Obstetric complications"),".*\\b3\\b.*") || vp(gv(f,"Obstetric complications"),".*\\b4\\b.*") || vp(gv(f,"Obstetric complications"),".*\\b5\\b.*") || vp(gv(f,"Obstetric complications"),".*\\b6\\b.*"))) || (!vp(gv(f,"Obstetric complications"),".*\\b6\\b.*")); };
  P["past obstetric complications other specify"] = function (f, fn) { return ((vp(gv(f,"Past obstetric complications"),".*\\b0\\b.*")) && (vp(gv(f,"Past obstetric complications"),".*\\b1\\b.*") ||
vp(gv(f,"Past obstetric complications"),".*\\b2\\b.*") || vp(gv(f,"Past obstetric complications"),".*\\b3\\b.*") || vp(gv(f,"Past obstetric complications"),".*\\b4\\b.*") || vp(gv(f,"Past obstetric complications"),".*\\b5\\b.*") || vp(gv(f,"Past obstetric complications"),".*\\b6\\b.*"))) || (!vp(gv(f,"Past obstetric complications"),".*\\b6\\b.*")); };
  P["Other Number of Newborns"] = function (f, fn) { return (gv(f,"Number of Newborns")!="4"); };
  P["Newborn 4 Information"] = function (f, fn) { return (gv(f,"Number of Newborns")!="4"); };
  P["Newborn 3 Information"] = function (f, fn) { return (gv(f,"Number of Newborns")!="3" && gv(f,"Number of Newborns")!="4"); };
  P["Newborn 2 Information"] = function (f, fn) { return (gv(f,"Number of Newborns")!="2" && gv(f,"Number of Newborns")!="3" && gv(f,"Number of Newborns")!="4"); };
  P["Number of wet diaper"] = function (f, fn) { return (gv(f,"Urine")!="1"); };
  P["Amniotic fluid abnormalities"] = function (f, fn) { return (!vp(gv(f,"Obstetric complications"),".*\\b5\\b.*")); };
  P["Obstetric condition at delivery Specify"] = function (f, fn) { return ((vp(gv(f,"Obstetric condition at delivery"),".*\\b0\\b.*")) && (vp(gv(f,"Obstetric condition at delivery"),".*\\b1\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b2\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b3\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b4\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b5\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b6\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b7\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b8\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b9\\b.*") || vp(gv(f,"Obstetric condition at delivery"),".*\\b10\\b.*"))) || (!vp(gv(f,"Obstetric condition at delivery"),".*\\b10\\b.*")); };
  P["If yes Duration ref"] = function (f, fn) { return (gv(f,"If yes, on HAART ref")!="1"); };
  P["Time of OTHER antibiotic administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b99\\b.*")); };
  P["If other - specify name:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b99\\b.*")); };
  P["Date of OTHER antibiotic administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b99\\b.*")); };
  P["Name of Antibiotic - Other (5):"] = function (f, fn) { return (gv(f,"Other(5)")!="1" && gv(f,"Other(5)")!="2" && gv(f,"Other(5)")!="3"); };
  P["Name of Antibiotic - Other (4):"] = function (f, fn) { return (gv(f,"Other(4)")!="1" && gv(f,"Other(4)")!="2" && gv(f,"Other(4)")!="3"); };
  P["Name of Antibiotic - Other (1):"] = function (f, fn) { return (gv(f,"Other(1)")!="1" && gv(f,"Other(1)")!="2" && gv(f,"Other(1)")!="3"); };
  P["Name of Antibiotic - Other (3):"] = function (f, fn) { return (gv(f,"Other(3)")!="1" && gv(f,"Other(3)")!="2" && gv(f,"Other(3)")!="3"); };
  P["Name of Antibiotic - Other (2):"] = function (f, fn) { return (gv(f,"Other(2)")!="1" && gv(f,"Other(2)")!="2" && gv(f,"Other(2)")!="3"); };
  P["If other - specify name:_apnea"] = function (f, fn) { return (!vp(gv(f,"If yes - Apnea Prevention/Treatment Administered"),".*\\b3\\b.*")); };
  P["Other Assessment"] = function (f, fn) { return (gv(f,"Assessment")!="4"); };
  P["If Other Cause of Death or Final Diagnosis - Specify n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="6"); };
  P["Was low birthweight (LBW) mentioned as a diagnosis or cause of death?"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="6"); };
  P["If Other Cause of Death or Final Diagnosis - Specify(secondary):"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="6"); };
  P["If other congenital cause/diagnosis - specify(secondary):"] = function (f, fn) { return (gv(f,"Sub-Categories of Congenital Malformations(secondary):")!="5"); };
  P["If other congenital cause/diagnosis - specify n"] = function (f, fn) { return (gv(f,"Sub-Categories of Congenital Malformations n")!="5"); };
  P["If other - full species/genus of microorganism:"] = function (f, fn) { return (gv(f,"Culture Positive Organism (Blood)")!="99"); };
  P["If other - full species/genus of microorganism CSF:"] = function (f, fn) { return (gv(f,"Culture Positive Organism (CSF)")!="99"); };
  P["If other - specify (First):"] = function (f, fn) { return (gv(f,"First Reason for Admission")!="16"); };
  P["Name of Antibiotic - Other (5) CSF:"] = function (f, fn) { return (gv(f,"Other(5) CSF")!="1" && gv(f,"Other(5) CSF")!="2" && gv(f,"Other(5) CSF")!="3"); };
  P["Name of Antibiotic - Other (4) CSF:"] = function (f, fn) { return (gv(f,"Other(4) CSF")!="1" && gv(f,"Other(4) CSF")!="2" && gv(f,"Other(4) CSF")!="3"); };
  P["If other infection cause/diagnosis - specify n"] = function (f, fn) { return (gv(f,"Sub-Categories of Infection n")!="8"); };
  P["If other infection cause/diagnosis - specify(secondary):"] = function (f, fn) { return (gv(f,"Sub-Categories of Infection(secondary):")!="8"); };
  P["If other intrapartum-related cause/diagnosis - specify(secondary):"] = function (f, fn) { return (gv(f,"Sub-Categories of Intrapartum-Related(secondary):")!="4"); };
  P["If other intrapartum-related cause/diagnosis - specify n"] = function (f, fn) { return (gv(f,"Sub-Categories of Intrapartum-Related n")!="4"); };
  P["If other - full species/genus of microorganism(secondary):"] = function (f, fn) { return (gv(f,"Culture Positive Organism(secondary):")!="99"); };
  P["Name of Antibiotic - Other (1) CSF:"] = function (f, fn) { return (gv(f,"Other(1) CSF")!="1" && gv(f,"Other(1) CSF")!="2" && gv(f,"Other(1) CSF")!="3"); };
  P["If other - what method?"] = function (f, fn) { return (gv(f,"If postnatal clinical gestational assessment - which method")!="4"); };
  P["If other prematurity cause/diagnosis - specify n"] = function (f, fn) { return (gv(f,"Sub-Categories of Prematurity n")!="4"); };
  P["If other prematurity cause/diagnosis - specify(secondary):"] = function (f, fn) { return (gv(f,"Sub-Categories of Prematurity(secondary):")!="4"); };
  P["If other - specify (Second):"] = function (f, fn) { return (gv(f,"Second Reason for Admission")!="16"); };
  P["Other significant events during current or previous pregnancy"] = function (f, fn) { return (!vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b6\\b.*")) || ((vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b0\\b.*")) && (vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b1\\b.*") ||
vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b2\\b.*") || vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b3\\b.*") || vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b4\\b.*") || vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b5\\b.*") || vp(gv(f,"Significant events during current or previous pregnancy"),".*\\b6\\b.*"))); };
  P["If other - specify (Third):"] = function (f, fn) { return (gv(f,"Third Reason for Admission")!="16"); };
  P["Name of Antibiotic - Other (3) CSF:"] = function (f, fn) { return (gv(f,"Other(3) CSF")!="1" && gv(f,"Other(3) CSF")!="2" && gv(f,"Other(3) CSF")!="3"); };
  P["Name of Antibiotic - Other (2) CSF:"] = function (f, fn) { return (gv(f,"Other(2) CSF")!="1" && gv(f,"Other(2) CSF")!="2" && gv(f,"Other(2) CSF")!="3"); };
  P["Stillbirth"] = function (f, fn) { return (gv(f,"birth outcome")!="2"); };
  P["DLT or NLT Oxygen Therapy Start time"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["Oxygen Therapy End date"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["DLT or NLT Oxygen Therapy end time"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["Oxygen Therapy Start date"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["Oxygen Therapy End time"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["Oxygen Therapy Start time"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["Oxygen saturation (%) level that led to the use of oxygen therapy"] = function (f, fn) { return (gv(f,"Oxygen Therapy Administered?")!="1"); };
  P["Peripheral Morphology"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b6\\b.*")); };
  P["Phototherapy End date"] = function (f, fn) { return (gv(f,"Phototherapy Administered?")!="1"); };
  P["Phototherapy Start date"] = function (f, fn) { return (gv(f,"Phototherapy Administered?")!="1"); };
  P["PIHCT"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b4\\b.*")); };
  P["Date of Piperazine administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b6\\b.*")); };
  P["Time of Piperazine administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b6\\b.*")); };
  P["Place of ANC Visit other"] = function (f, fn) { return (!vp(gv(f,"Place of ANC Visit"),".*\\b5\\b.*")); };
  P["PLT inv n"] = function (f, fn) { return (!vp(gv(f,"CBC n"),".*\\b4\\b.*")); };
  P["If postnatal clinical gestational assessment - which method"] = function (f, fn) { return (gv(f,"What method was used to measure gestational age")!="3"); };
  P["Sub-Categories of Prematurity(secondary):"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (Secondary)")!="2"); };
  P["P inv n"] = function (f, fn) { return (!vp(gv(f,"Serum electrolyte"),".*\\b5\\b.*")); };
  P["Raptured"] = function (f, fn) { return (gv(f,"Membrane Status")!="2"); };
  P["RBS Level"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b8\\b.*")); };
  P["Referring health facility"] = function (f, fn) { return (gv(f,"Place of delivery")!="2"); };
  P["Registration Number:"] = function (f, fn) { return (!vp(gv(f,"Baby Hospital ID / Registration Number available?"),".*\\b2\\b.*")); };
  P["Anti D given ref"] = function (f, fn) { return (gv(f,"RH ref")!="0"); };
  P["COOMB’S test ref"] = function (f, fn) { return (gv(f,"RH ref")!="0"); };
  P["If yes - select antibiotic(s)"] = function (f, fn) { return (gv(f,"Antibiotics administered?")!="1"); };
  P["If yes - please specify the full name of the other isolated microorganism(s) CSF?"] = function (f, fn) { return (gv(f,"Are multiple microorganisms cultured from the same CSF culture sample?")!="1"); };
  P["Stillbirth newborn 2"] = function (f, fn) { return (gv(f,"birth outcome newborn 2")!="2"); };
  P["Stillbirth newborn 3"] = function (f, fn) { return (gv(f,"birth outcome newborn 3")!="2"); };
  P["Stillbirth newborn 4"] = function (f, fn) { return (gv(f,"birth outcome newborn 4")!="2"); };
  P["Stool Exam"] = function (f, fn) { return (!vp(gv(f,"Other Laboratory Investigations"),".*\\b9\\b.*")); };
  P["Sub-Categories of Congenital Malformations n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="1"); };
  P["Sub-Categories of Infection n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="3"); };
  P["If infection - is it hospital-acquired n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="3"); };
  P["Sub-Categories of Intrapartum-Related n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="4"); };
  P["Sub-Categories of Jaundice (Pathological) n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="5"); };
  P["Sub-Categories of Prematurity n"] = function (f, fn) { return (gv(f,"Final Discharge Diagnosis/Cause of Death (primary)")!="2"); };
  P["Time of Tazobactam administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b21\\b.*")); };
  P["Date of Tazobactam administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b21\\b.*")); };
  P["Temperature"] = function (f, fn) { if (fn === "NICU Admission Careform") return (gv(f,"Temperature measured in (°C) or (°F)?")!="1"); return false; };
  P["Temperature on admission (°F):"] = function (f, fn) { return (gv(f,"Temperature measured in (°C) or (°F)?")!="2"); };
  P["TF ordered total/intake (ml/kg/day)"] = function (f, fn) { return (!vp(gv(f,"Type of feeding"),".*\\b6\\b.*")); };
  P["Total Bilirubin inv n"] = function (f, fn) { return (!vp(gv(f,"Liver function n"),".*\\b4\\b.*")); };
  P["Transfusion date"] = function (f, fn) { return (gv(f,"Transfusion given?")!="1"); };
  P["Twin B FHB"] = function (f, fn) { return (gv(f,"Twin")!="1"); };
  P["Twin B Presentation"] = function (f, fn) { return (gv(f,"Twin")!="1"); };
  P["Twin A Presentation"] = function (f, fn) { return (gv(f,"Twin")!="1"); };
  P["Twin A FHB"] = function (f, fn) { return (gv(f,"Twin")!="1"); };
  P["Type of Diabetes"] = function (f, fn) { return (!vp(gv(f,"Maternal Chronic Conditions:"),".*\\b1\\b.*")); };
  P["Type of Hypertension"] = function (f, fn) { return (!vp(gv(f,"Maternal Chronic Conditions:"),".*\\b2\\b.*")); };
  P["If other specify:"] = function (f, fn) { if (fn === "NICU Admission Careform") return (!vp(gv(f,"Maternal Chronic Conditions:"),".*\\b99\\b.*")); return false; };
  P["What Type of Pre-Existing Diabetes"] = function (f, fn) { return (gv(f,"Type of Diabetes")!="2"); };
  P["Ketone"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["Leucocyte esterase"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["Protein"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["Bacteria"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["WBC urinalysis"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["Nitrate"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["Sugar"] = function (f, fn) { return (gv(f,"Urinalysis")!="1"); };
  P["Duration"] = function (f, fn) { return (gv(f,"Uterine Contractions in 10 min")!="1"); };
  P["Frequency"] = function (f, fn) { return (gv(f,"Uterine Contractions in 10 min")!="1"); };
  P["Date of Vancomycin administration"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b8\\b.*")); };
  P["Time of Vancomycin administration:"] = function (f, fn) { return (!vp(gv(f,"If yes - select antibiotic(s)"),".*\\b8\\b.*")); };
  P["date completed ref"] = function (f, fn) { return (gv(f,"VDRL ref")!="1"); };
  P["VDRL Treatment ref"] = function (f, fn) { return (gv(f,"VDRL ref")!="1"); };
  P["Color of Vomiting"] = function (f, fn) { return (gv(f,"Vomiting")!="1"); };
  P["WBC inv n"] = function (f, fn) { return (!vp(gv(f,"CBC n"),".*\\b1\\b.*")); };
  P["Weeks:"] = function (f, fn) { return (gv(f,"Gestational Age format")!="1" && gv(f,"Gestational Age format")!="3" && gv(f,"Gestational Age format")!="4" && gv(f,"Gestational Age format")!="5"); };
  P["What anticonvulsants are administered?"] = function (f, fn) { return (gv(f,"Anticonvulsants administered?")!="1"); };
  P["What method was used to measure gestational age"] = function (f, fn) { return (gv(f,"Is the method used to calculate gestational age known?")!="1"); };
  P["what was done to prevent death"] = function (f, fn) { return (gv(f,"Newborn status at discharge n")!="0"); };
  P["Year of Maternal Date of Birth (DOB)"] = function (f, fn) { return (gv(f,"Maternal date of birth (DOB) information")!="1" && gv(f,"Maternal date of birth (DOB) information")!="2" && gv(f,"Maternal date of birth (DOB) information")!="3"); };
  return {
    "Adherent Clot": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If Yes, approximate area affected", P["If Yes, approximate area affected"]); return c; },
    "ANC Contact": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Number of ANC contacts", P["Number of ANC contacts"]); ap(c, formName, f, "Place of ANC Visit", P["Place of ANC Visit"]); ap(c, formName, f, "Provisions at the ANC", P["Provisions at the ANC"]); return c; },
    "ANC visit": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Number of ANC visits n", P["Number of ANC visits n"]); ap(c, formName, f, "Place of ANC follow up", P["Place of ANC follow up"]); return c; },
    "ANC Visit ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "place of ANC follow up ref", P["place of ANC follow up ref"]); return c; },
    "Antibiotics administered?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes - select antibiotic(s)", P["If yes - select antibiotic(s)"]); return c; },
    "Anticonvulsants administered?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "What anticonvulsants are administered?", P["What anticonvulsants are administered?"]); return c; },
    "Any abnormality from System Examination": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Abdomen n", P["Abdomen n"]); ap(c, formName, f, "CENTRAL NERVOUS SYSTEM", P["CENTRAL NERVOUS SYSTEM"]); ap(c, formName, f, "CHEST n", P["CHEST n"]); ap(c, formName, f, "CVS adm n", P["CVS adm n"]); ap(c, formName, f, "GENITALIA n", P["GENITALIA n"]); ap(c, formName, f, "HEENT n", P["HEENT n"]); ap(c, formName, f, "INTEGUMENTARY SYSTEM n", P["INTEGUMENTARY SYSTEM n"]); ap(c, formName, f, "LGS n", P["LGS n"]); ap(c, formName, f, "MUSCULOSKELETAL SYSTEM", P["MUSCULOSKELETAL SYSTEM"]); ap(c, formName, f, "NECK n", P["NECK n"]); ne(c, f, "Any abnormality from System Examination"); return c; },
    "APGAR score known": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Apgar Score 10th min", P["Apgar Score 10th min"]); ap(c, formName, f, "Apgar Score 1st min", P["Apgar Score 1st min"]); ap(c, formName, f, "Apgar Score 5th min", P["Apgar Score 5th min"]); ap(c, formName, f, "if Unknown", P["if Unknown"]); return c; },
    "Apnea Prevention/Treatment": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes - Apnea Prevention/Treatment Administered", P["If yes - Apnea Prevention/Treatment Administered"]); return c; },
    "Are multiple microorganisms cultured from the same blood culture sample?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes - please specify the full name of the other isolated microorganism(s)?", P["If yes - please specify the full name of the other isolated microorganism(s)?"]); return c; },
    "Are multiple microorganisms cultured from the same CSF culture sample?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes - please specify the full name of the other isolated microorganism(s) CSF?", P["If yes - please specify the full name of the other isolated microorganism(s) CSF?"]); return c; },
    "Asphyxia": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Asphyxia stage", P["Asphyxia stage"]); return c; },
    "Assessment": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Other Assessment", P["Other Assessment"]); return c; },
    "Baby Hospital ID / Registration Number available?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Baby Hospital ID Number:", P["Baby Hospital ID Number:"]); ap(c, formName, f, "Registration Number:", P["Registration Number:"]); return c; },
    "Bilirubin tested?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "bilirubin value (mg/dL)", P["bilirubin value (mg/dL)"]); ap(c, formName, f, "How is bilirubin measured", P["How is bilirubin measured"]); return c; },
    "birth outcome": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Stillbirth", P["Stillbirth"]); return c; },
    "birth outcome newborn 2": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Stillbirth newborn 2", P["Stillbirth newborn 2"]); return c; },
    "birth outcome newborn 3": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Stillbirth newborn 3", P["Stillbirth newborn 3"]); return c; },
    "birth outcome newborn 4": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Stillbirth newborn 4", P["Stillbirth newborn 4"]); return c; },
    "Blood culture": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Organism n", P["Organism n"]); ap(c, formName, f, "Sensitivity n", P["Sensitivity n"]); return c; },
    "Blood culture for suspected sepsis": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Are multiple microorganisms cultured from the same blood culture sample?", P["Are multiple microorganisms cultured from the same blood culture sample?"]); ap(c, formName, f, "Culture Positive Organism (Blood)", P["Culture Positive Organism (Blood)"]); ap(c, formName, f, "Date blood culture result received", P["Date blood culture result received"]); ap(c, formName, f, "Date of blood collection for the blood culture", P["Date of blood collection for the blood culture"]); ap(c, formName, f, "If culture positive - is antibiotic susceptibility testing done", P["If culture positive - is antibiotic susceptibility testing done"]); ap(c, formName, f, "Time blood culture result received", P["Time blood culture result received"]); ap(c, formName, f, "Time of blood collection:", P["Time of blood collection:"]); return c; },
    "Blood group done ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "RH ref", P["RH ref"]); return c; },
    "Blood sugar on admission known?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "What units is blood sugar measured in", P["What units is blood sugar measured in"]); return c; },
    "CBC": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Granulocyte", P["Granulocyte"]); ap(c, formName, f, "Hemoglobin", P["Hemoglobin"]); ap(c, formName, f, "Platelet", P["Platelet"]); ap(c, formName, f, "WBC", P["WBC"]); return c; },
    "CBC n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ANC inv n", P["ANC inv n"]); ap(c, formName, f, "HCT inv n", P["HCT inv n"]); ap(c, formName, f, "Hg inv n", P["Hg inv n"]); ap(c, formName, f, "PLT inv n", P["PLT inv n"]); ap(c, formName, f, "WBC inv n", P["WBC inv n"]); return c; },
    "Co-existing Medical Complications": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Co-existing Medical Complications Others Specify", P["Co-existing Medical Complications Others Specify"]); ne(c, f, "Co-existing Medical Complications"); return c; },
    "Coagulation profile": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "INR", P["INR"]); ap(c, formName, f, "PT", P["PT"]); ap(c, formName, f, "PTT", P["PTT"]); return c; },
    "CPAP Administered": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "CPAP End Date", P["CPAP End Date"]); ap(c, formName, f, "CPAP End Time", P["CPAP End Time"]); ap(c, formName, f, "CPAP Start Date", P["CPAP Start Date"]); ap(c, formName, f, "CPAP Start Time", P["CPAP Start Time"]); ap(c, formName, f, "DLT or NLT cpap end time", P["DLT or NLT cpap end time"]); ap(c, formName, f, "DLT or NLT cpap start time", P["DLT or NLT cpap start time"]); ap(c, formName, f, "Does CPAP require electrical power", P["Does CPAP require electrical power"]); ap(c, formName, f, "Oxygen saturation (%) level that led to the use of CPAP", P["Oxygen saturation (%) level that led to the use of CPAP"]); ap(c, formName, f, "Type of CPAP machine used", P["Type of CPAP machine used"]); ap(c, formName, f, "Why CPAP stopped", P["Why CPAP stopped"]); return c; },
    "CSF culture for suspected meningitis": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Are multiple microorganisms cultured from the same CSF culture sample?", P["Are multiple microorganisms cultured from the same CSF culture sample?"]); ap(c, formName, f, "Culture Positive Organism (CSF)", P["Culture Positive Organism (CSF)"]); ap(c, formName, f, "Date CSF collection for the CSF culture", P["Date CSF collection for the CSF culture"]); ap(c, formName, f, "Date CSF culture result received", P["Date CSF culture result received"]); ap(c, formName, f, "If culture positive - is antibiotic susceptibility testing done CSF", P["If culture positive - is antibiotic susceptibility testing done CSF"]); ap(c, formName, f, "Time CSF culture result received", P["Time CSF culture result received"]); ap(c, formName, f, "Time of CSF collection:", P["Time of CSF collection:"]); return c; },
    "Culture done": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "culture growth", P["culture growth"]); ap(c, formName, f, "last culture date", P["last culture date"]); ap(c, formName, f, "sensitivity", P["sensitivity"]); return c; },
    "Culture Positive Organism (Blood)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If full name available - full species/genus of microorganism:", P["If full name available - full species/genus of microorganism:"]); ap(c, formName, f, "If other - full species/genus of microorganism:", P["If other - full species/genus of microorganism:"]); return c; },
    "Culture Positive Organism (CSF)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If full name available - full species/genus of microorganism CSF:", P["If full name available - full species/genus of microorganism CSF:"]); ap(c, formName, f, "If other - full species/genus of microorganism CSF:", P["If other - full species/genus of microorganism CSF:"]); return c; },
    "Culture Positive Organism(secondary):": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If full name available - full species/genus of microorganism(secondary):", P["If full name available - full species/genus of microorganism(secondary):"]); ap(c, formName, f, "If other - full species/genus of microorganism(secondary):", P["If other - full species/genus of microorganism(secondary):"]); return c; },
    "Danger sign present": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Other danger sign", P["Other danger sign"]); ne(c, f, "Danger sign present"); return c; },
    "Delivery n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Indication n", P["Indication n"]); return c; },
    "Did breast milk feeding initiated? (either directly from the breast or indirectly expressed breast milk)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "DLT or NLT breast milk feed initiation time", P["DLT or NLT breast milk feed initiation time"]); ap(c, formName, f, "If Yes, Date of initiation of breast milk feeding?", P["If Yes, Date of initiation of breast milk feeding?"]); ap(c, formName, f, "If Yes, Time of initiation of breast milk feeding?", P["If Yes, Time of initiation of breast milk feeding?"]); return c; },
    "Did direct breast feeding initiated? (put the baby on the chest of the mother with or without breastmilk feeding)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "DLT or NLTdirect breast feeding initiation time", P["DLT or NLTdirect breast feeding initiation time"]); ap(c, formName, f, "If Yes, Date of initiation of direct breasfeeding (with or without breastmilk feeding)?", P["If Yes, Date of initiation of direct breasfeeding (with or without breastmilk feeding)?"]); ap(c, formName, f, "If Yes, Time of initiation of direct breasfeeding (with or without breastmilk feeding)?", P["If Yes, Time of initiation of direct breasfeeding (with or without breastmilk feeding)?"]); return c; },
    "Does the baby have seizures?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Anticonvulsants administered?", P["Anticonvulsants administered?"]); return c; },
    "Does the infant receive mechanical ventilation?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Mechanical Ventilation End Date", P["Mechanical Ventilation End Date"]); ap(c, formName, f, "Mechanical Ventilation End Time", P["Mechanical Ventilation End Time"]); ap(c, formName, f, "Mechanical Ventilation Start Date", P["Mechanical Ventilation Start Date"]); ap(c, formName, f, "Mechanical Ventilation Start Time", P["Mechanical Ventilation Start Time"]); ap(c, formName, f, "Oxygen saturation (%) level that led to the use of mechanical ventilation", P["Oxygen saturation (%) level that led to the use of mechanical ventilation"]); return c; },
    "Drug type mgso4": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Maintenance dose mgso4", P["Maintenance dose mgso4"]); return c; },
    "Dysmorphysim": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Dysmorphic feature", P["Dysmorphic feature"]); return c; },
    "Estimated by: Obstetric Ultrasound ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If Obstetric Ultrasound, done at ref", P["If Obstetric Ultrasound, done at ref"]); ap(c, formName, f, "LNMP uts ref", P["LNMP uts ref"]); return c; },
    "Final Discharge Diagnosis/Cause of Death (primary)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If infection - is it hospital-acquired n", P["If infection - is it hospital-acquired n"]); ap(c, formName, f, "If Other Cause of Death or Final Diagnosis - Specify n", P["If Other Cause of Death or Final Diagnosis - Specify n"]); ap(c, formName, f, "Sub-Categories of Congenital Malformations n", P["Sub-Categories of Congenital Malformations n"]); ap(c, formName, f, "Sub-Categories of Infection n", P["Sub-Categories of Infection n"]); ap(c, formName, f, "Sub-Categories of Intrapartum-Related n", P["Sub-Categories of Intrapartum-Related n"]); ap(c, formName, f, "Sub-Categories of Jaundice (Pathological) n", P["Sub-Categories of Jaundice (Pathological) n"]); ap(c, formName, f, "Sub-Categories of Prematurity n", P["Sub-Categories of Prematurity n"]); return c; },
    "Final Discharge Diagnosis/Cause of Death (Secondary)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If infection - is it hospital-acquired(secondary)?", P["If infection - is it hospital-acquired(secondary)?"]); ap(c, formName, f, "If Other Cause of Death or Final Diagnosis - Specify(secondary):", P["If Other Cause of Death or Final Diagnosis - Specify(secondary):"]); ap(c, formName, f, "Sub-Categories of Congenital Malformations(secondary):", P["Sub-Categories of Congenital Malformations(secondary):"]); ap(c, formName, f, "Sub-Categories of Infection(secondary):", P["Sub-Categories of Infection(secondary):"]); ap(c, formName, f, "Sub-Categories of Intrapartum-Related(secondary):", P["Sub-Categories of Intrapartum-Related(secondary):"]); ap(c, formName, f, "Sub-Categories of Jaundice (Pathological)(secondary):", P["Sub-Categories of Jaundice (Pathological)(secondary):"]); ap(c, formName, f, "Sub-Categories of Prematurity(secondary):", P["Sub-Categories of Prematurity(secondary):"]); ap(c, formName, f, "Was low birthweight (LBW) mentioned as a diagnosis or cause of death?", P["Was low birthweight (LBW) mentioned as a diagnosis or cause of death?"]); return c; },
    "First Reason for Admission": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other - specify (First):", P["If other - specify (First):"]); return c; },
    "Gestational Age": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Gestational Age format", P["Gestational Age format"]); return c; },
    "Gestational Age format": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Days:", P["Days:"]); ap(c, formName, f, "Months:", P["Months:"]); ap(c, formName, f, "Weeks:", P["Weeks:"]); return c; },
    "Gravida": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "History of Abortion", P["History of Abortion"]); ap(c, formName, f, "History of Ectopic Pregnancy", P["History of Ectopic Pregnancy"]); ap(c, formName, f, "History of GTD", P["History of GTD"]); ap(c, formName, f, "Number of cesarean delivery", P["Number of cesarean delivery"]); ap(c, formName, f, "Number of Operative vaginal delivery", P["Number of Operative vaginal delivery"]); ap(c, formName, f, "Number of SVD", P["Number of SVD"]); ap(c, formName, f, "Parity", P["Parity"]); return c; },
    "History of Abortion": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Induced", P["Induced"]); ap(c, formName, f, "Number of Previous Abortions", P["Number of Previous Abortions"]); ap(c, formName, f, "Spontaneous", P["Spontaneous"]); return c; },
    "HIV Result": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ARV Px for Newborn", P["ARV Px for Newborn"]); ap(c, formName, f, "ARV Rx for Mother", P["ARV Rx for Mother"]); return c; },
    "HIV Test Result pp": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ARV Rx for Mother (By type) pp", P["ARV Rx for Mother (By type) pp"]); ap(c, formName, f, "ARV Rx for Newborn (By type) pp", P["ARV Rx for Newborn (By type) pp"]); return c; },
    "HIV Tested pp": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "HIV Test Result pp", P["HIV Test Result pp"]); return c; },
    "HIV Testing Accepted": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "HIV Result", P["HIV Result"]); return c; },
    "If culture positive - is antibiotic susceptibility testing done": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Amikacin?", P["Amikacin?"]); ap(c, formName, f, "Amoxycillin?", P["Amoxycillin?"]); ap(c, formName, f, "Ampicillin?", P["Ampicillin?"]); ap(c, formName, f, "Benzathine Penicillin?", P["Benzathine Penicillin?"]); ap(c, formName, f, "Cefotaxime?", P["Cefotaxime?"]); ap(c, formName, f, "Ceftazidime?", P["Ceftazidime?"]); ap(c, formName, f, "Ceftriaxone?", P["Ceftriaxone?"]); ap(c, formName, f, "Clindamycin?", P["Clindamycin?"]); ap(c, formName, f, "Crystalline Penicillin?", P["Crystalline Penicillin?"]); ap(c, formName, f, "Flucloxacillin?", P["Flucloxacillin?"]); ap(c, formName, f, "Gentamicin?", P["Gentamicin?"]); ap(c, formName, f, "Levofloxacin?", P["Levofloxacin?"]); ap(c, formName, f, "Meropenem?", P["Meropenem?"]); ap(c, formName, f, "Metronidazole?", P["Metronidazole?"]); ap(c, formName, f, "Other(1)", P["Other(1)"]); ap(c, formName, f, "Other(2)", P["Other(2)"]); ap(c, formName, f, "Other(3)", P["Other(3)"]); ap(c, formName, f, "Other(4)", P["Other(4)"]); ap(c, formName, f, "Other(5)", P["Other(5)"]); ap(c, formName, f, "Piperazine?", P["Piperazine?"]); ap(c, formName, f, "Vancomycin?", P["Vancomycin?"]); return c; },
    "If culture positive - is antibiotic susceptibility testing done CSF": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Amikacin CSF?", P["Amikacin CSF?"]); ap(c, formName, f, "Amoxycillin CSF?", P["Amoxycillin CSF?"]); ap(c, formName, f, "Ampicillin CSF?", P["Ampicillin CSF?"]); ap(c, formName, f, "Benzathine Penicillin CSF?", P["Benzathine Penicillin CSF?"]); ap(c, formName, f, "Cefotaxime CSF?", P["Cefotaxime CSF?"]); ap(c, formName, f, "Ceftazidime CSF?", P["Ceftazidime CSF?"]); ap(c, formName, f, "Ceftriaxone CSF?", P["Ceftriaxone CSF?"]); ap(c, formName, f, "Clindamycin CSF?", P["Clindamycin CSF?"]); ap(c, formName, f, "Crystalline Penicillin CSF?", P["Crystalline Penicillin CSF?"]); ap(c, formName, f, "Flucloxacillin CSF?", P["Flucloxacillin CSF?"]); ap(c, formName, f, "Gentamicin CSF?", P["Gentamicin CSF?"]); ap(c, formName, f, "Levofloxacin CSF?", P["Levofloxacin CSF?"]); ap(c, formName, f, "Meropenem CSF?", P["Meropenem CSF?"]); ap(c, formName, f, "Metronidazole CSF?", P["Metronidazole CSF?"]); ap(c, formName, f, "Other(1) CSF", P["Other(1) CSF"]); ap(c, formName, f, "Other(2) CSF", P["Other(2) CSF"]); ap(c, formName, f, "Other(3) CSF", P["Other(3) CSF"]); ap(c, formName, f, "Other(4) CSF", P["Other(4) CSF"]); ap(c, formName, f, "Other(5) CSF", P["Other(5) CSF"]); ap(c, formName, f, "Piperazine CSF?", P["Piperazine CSF?"]); ap(c, formName, f, "Vancomycin CSF?", P["Vancomycin CSF?"]); return c; },
    "If postnatal clinical gestational assessment - which method": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other - what method?", P["If other - what method?"]); return c; },
    "If yes - Apnea Prevention/Treatment Administered": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other - specify name:_apnea", P["If other - specify name:_apnea"]); return c; },
    "If yes - select antibiotic(s)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Date of Amikacin administration", P["Date of Amikacin administration"]); ap(c, formName, f, "Date of Amoxicillin administration", P["Date of Amoxicillin administration"]); ap(c, formName, f, "Date of Ampicillin administration", P["Date of Ampicillin administration"]); ap(c, formName, f, "Date of Benzathine Penicillin administration", P["Date of Benzathine Penicillin administration"]); ap(c, formName, f, "Date of Cefalexin administration", P["Date of Cefalexin administration"]); ap(c, formName, f, "Date of Cefixime administration", P["Date of Cefixime administration"]); ap(c, formName, f, "Date of Cefotaxime administration", P["Date of Cefotaxime administration"]); ap(c, formName, f, "Date of Ceftazidime administration", P["Date of Ceftazidime administration"]); ap(c, formName, f, "Date of Ceftriaxone administration", P["Date of Ceftriaxone administration"]); ap(c, formName, f, "Date of Ciprofloxacin administration", P["Date of Ciprofloxacin administration"]); ap(c, formName, f, "Date of Clindamycin administration", P["Date of Clindamycin administration"]); ap(c, formName, f, "Date of Cloxacillin administration", P["Date of Cloxacillin administration"]); ap(c, formName, f, "Date of Crystalline Penicillin administration", P["Date of Crystalline Penicillin administration"]); ap(c, formName, f, "Date of Flucloxacillin administration", P["Date of Flucloxacillin administration"]); ap(c, formName, f, "Date of Gentamicin administration", P["Date of Gentamicin administration"]); ap(c, formName, f, "Date of Levofloxacin administration", P["Date of Levofloxacin administration"]); ap(c, formName, f, "Date of Meropenem administration", P["Date of Meropenem administration"]); ap(c, formName, f, "Date of Metronidazole administration", P["Date of Metronidazole administration"]); ap(c, formName, f, "Date of OTHER antibiotic administration", P["Date of OTHER antibiotic administration"]); ap(c, formName, f, "Date of Piperazine administration", P["Date of Piperazine administration"]); ap(c, formName, f, "Date of Tazobactam administration", P["Date of Tazobactam administration"]); ap(c, formName, f, "Date of Vancomycin administration", P["Date of Vancomycin administration"]); ap(c, formName, f, "If other - specify name:", P["If other - specify name:"]); ap(c, formName, f, "Time of Amikacin administration:", P["Time of Amikacin administration:"]); ap(c, formName, f, "Time of Amoxicillin administration:", P["Time of Amoxicillin administration:"]); ap(c, formName, f, "Time of Ampicillin administration:", P["Time of Ampicillin administration:"]); ap(c, formName, f, "Time of Benzathine Penicillin administration:", P["Time of Benzathine Penicillin administration:"]); ap(c, formName, f, "Time of Cefalexin administration:", P["Time of Cefalexin administration:"]); ap(c, formName, f, "Time of Cefixime administration:", P["Time of Cefixime administration:"]); ap(c, formName, f, "Time of Cefotaxime administration:", P["Time of Cefotaxime administration:"]); ap(c, formName, f, "Time of Ceftazidime administration:", P["Time of Ceftazidime administration:"]); ap(c, formName, f, "Time of Ceftriaxone administration:", P["Time of Ceftriaxone administration:"]); ap(c, formName, f, "Time of Ciprofloxacin administration:", P["Time of Ciprofloxacin administration:"]); ap(c, formName, f, "Time of Clindamycin administration:", P["Time of Clindamycin administration:"]); ap(c, formName, f, "Time of Cloxacillin administration:", P["Time of Cloxacillin administration:"]); ap(c, formName, f, "Time of Crystalline Penicillin administration:", P["Time of Crystalline Penicillin administration:"]); ap(c, formName, f, "Time of Flucloxacillin administration:", P["Time of Flucloxacillin administration:"]); ap(c, formName, f, "Time of Gentamicin administration:", P["Time of Gentamicin administration:"]); ap(c, formName, f, "Time of Levofloxacin administration:", P["Time of Levofloxacin administration:"]); ap(c, formName, f, "Time of Meropenem administration:", P["Time of Meropenem administration:"]); ap(c, formName, f, "Time of Metronidazole administration:", P["Time of Metronidazole administration:"]); ap(c, formName, f, "Time of OTHER antibiotic administration:", P["Time of OTHER antibiotic administration:"]); ap(c, formName, f, "Time of Piperazine administration:", P["Time of Piperazine administration:"]); ap(c, formName, f, "Time of Tazobactam administration:", P["Time of Tazobactam administration:"]); ap(c, formName, f, "Time of Vancomycin administration:", P["Time of Vancomycin administration:"]); return c; },
    "If yes, on HAART ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes Duration ref", P["If yes Duration ref"]); return c; },
    "Indication": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Fetal distress", P["Fetal distress"]); ap(c, formName, f, "Indication other", P["Indication other"]); return c; },
    "Instrumental delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Delivery Details", P["Delivery Details"]); ap(c, formName, f, "Instrument Used", P["Instrument Used"]); ap(c, formName, f, "Instrumental Delivery Outcome", P["Instrumental Delivery Outcome"]); ap(c, formName, f, "Newborn Complications", P["Newborn Complications"]); ap(c, formName, f, "Prerequisite during application", P["Prerequisite during application"]); return c; },
    "Is the method used to calculate gestational age known?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "What method was used to measure gestational age", P["What method was used to measure gestational age"]); return c; },
    "Is the newborn from a singleton delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If multiple - order this newborn was delivered?", P["If multiple - order this newborn was delivered?"]); ap(c, formName, f, "Multiple Births:", P["Multiple Births:"]); return c; },
    "IV fluids administered?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "IV Fluids End date", P["IV Fluids End date"]); ap(c, formName, f, "IV Fluids Start date", P["IV Fluids Start date"]); return c; },
    "IVF received": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ml/kg/day", P["ml/kg/day"]); return c; },
    "Jaundice": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Level of jaundice", P["Level of jaundice"]); return c; },
    "Kmc done": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Hrs on KMC", P["Hrs on KMC"]); ap(c, formName, f, "Who is doing KMC(Mother/Surrogate)", P["Who is doing KMC(Mother/Surrogate)"]); return c; },
    "Liver function n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ALP inv n", P["ALP inv n"]); ap(c, formName, f, "ALT n", P["ALT n"]); ap(c, formName, f, "AST n", P["AST n"]); ap(c, formName, f, "Direct Bilirubin inv n", P["Direct Bilirubin inv n"]); ap(c, formName, f, "Indirect Bilirubin inv n", P["Indirect Bilirubin inv n"]); ap(c, formName, f, "Total Bilirubin inv n", P["Total Bilirubin inv n"]); return c; },
    "Liver function test": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ALP", P["ALP"]); ap(c, formName, f, "ALT", P["ALT"]); ap(c, formName, f, "AST", P["AST"]); return c; },
    "LNMP known": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "LNMP Date", P["LNMP Date"]); return c; },
    "LNMP known n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "amenorrheic for how many months", P["amenorrheic for how many months"]); ap(c, formName, f, "LNMP n", P["LNMP n"]); return c; },
    "Maternal Chronic Conditions:": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other specify:", P["If other specify:"]); ap(c, formName, f, "Type of Diabetes", P["Type of Diabetes"]); ap(c, formName, f, "Type of Hypertension", P["Type of Hypertension"]); ne(c, f, "Maternal Chronic Conditions:"); return c; },
    "Maternal date of birth (DOB) information": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Day of Maternal Date of Birth (DOB):", P["Day of Maternal Date of Birth (DOB):"]); ap(c, formName, f, "Month of Maternal Date of Birth (DOB):", P["Month of Maternal Date of Birth (DOB):"]); ap(c, formName, f, "Year of Maternal Date of Birth (DOB)", P["Year of Maternal Date of Birth (DOB)"]); return c; },
    "Maternal medication during pregnancy and labor": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Specify Other medication n", P["Specify Other medication n"]); ne(c, f, "Maternal medication during pregnancy and labor"); return c; },
    "Membrane Status": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Raptured", P["Raptured"]); return c; },
    "Mode of delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Episiothomy", P["Episiothomy"]); ap(c, formName, f, "Indication", P["Indication"]); return c; },
    "Mother and newborn referred for care/support": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes, specify facility or service", P["If yes, specify facility or service"]); return c; },
    "Mother HIV status n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "HIV Treatment for Baby:", P["HIV Treatment for Baby:"]); ap(c, formName, f, "HIV Treatment for Mother:", P["HIV Treatment for Mother:"]); ap(c, formName, f, "Infant given prophylaxis", P["Infant given prophylaxis"]); ap(c, formName, f, "on HAART", P["on HAART"]); return c; },
    "Mother PICT ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "ARV drugs ref", P["ARV drugs ref"]); ap(c, formName, f, "CD4/date ref", P["CD4/date ref"]); ap(c, formName, f, "If yes, on HAART ref", P["If yes, on HAART ref"]); ap(c, formName, f, "Infant prophylaxis started ref", P["Infant prophylaxis started ref"]); ap(c, formName, f, "Viral load/date ref", P["Viral load/date ref"]); return c; },
    "Neonatal resuscitation done": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Bag and Mask", P["Bag and Mask"]); ap(c, formName, f, "Chest compression", P["Chest compression"]); ap(c, formName, f, "Duration of resuscitation", P["Duration of resuscitation"]); ap(c, formName, f, "Epinephrine doses", P["Epinephrine doses"]); ap(c, formName, f, "Fluid administered", P["Fluid administered"]); ap(c, formName, f, "If done tick what was done", P["If done tick what was done"]); return c; },
    "Newborn status at discharge n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Discharge Outcome n", P["Discharge Outcome n"]); ap(c, formName, f, "what was done to prevent death", P["what was done to prevent death"]); return c; },
    "Number of Newborns": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Newborn 2 Information", P["Newborn 2 Information"]); ap(c, formName, f, "Newborn 3 Information", P["Newborn 3 Information"]); ap(c, formName, f, "Newborn 4 Information", P["Newborn 4 Information"]); ap(c, formName, f, "Other Number of Newborns", P["Other Number of Newborns"]); return c; },
    "Obstetric complications": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Amniotic fluid abnormalities", P["Amniotic fluid abnormalities"]); ap(c, formName, f, "Obstetric complications Others", P["Obstetric complications Others"]); ne(c, f, "Obstetric complications"); return c; },
    "Obstetric condition at delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Obstetric condition at delivery Specify", P["Obstetric condition at delivery Specify"]); ne(c, f, "Obstetric condition at delivery"); return c; },
    "Other Laboratory Investigations": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Blood film", P["Blood film"]); ap(c, formName, f, "HBsAg", P["HBsAg"]); ap(c, formName, f, "LDH", P["LDH"]); ap(c, formName, f, "Peripheral Morphology", P["Peripheral Morphology"]); ap(c, formName, f, "PIHCT", P["PIHCT"]); ap(c, formName, f, "RBS Level", P["RBS Level"]); ap(c, formName, f, "Stool Exam", P["Stool Exam"]); return c; },
    "Other(1)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (1):", P["Name of Antibiotic - Other (1):"]); return c; },
    "Other(1) CSF": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (1) CSF:", P["Name of Antibiotic - Other (1) CSF:"]); return c; },
    "Other(2)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (2):", P["Name of Antibiotic - Other (2):"]); return c; },
    "Other(2) CSF": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (2) CSF:", P["Name of Antibiotic - Other (2) CSF:"]); return c; },
    "Other(3)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (3):", P["Name of Antibiotic - Other (3):"]); return c; },
    "Other(3) CSF": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (3) CSF:", P["Name of Antibiotic - Other (3) CSF:"]); return c; },
    "Other(4)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (4):", P["Name of Antibiotic - Other (4):"]); return c; },
    "Other(4) CSF": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (4) CSF:", P["Name of Antibiotic - Other (4) CSF:"]); return c; },
    "Other(5)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (5):", P["Name of Antibiotic - Other (5):"]); return c; },
    "Other(5) CSF": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Name of Antibiotic - Other (5) CSF:", P["Name of Antibiotic - Other (5) CSF:"]); return c; },
    "Oxygen Therapy Administered?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "DLT or NLT Oxygen Therapy end time", P["DLT or NLT Oxygen Therapy end time"]); ap(c, formName, f, "DLT or NLT Oxygen Therapy Start time", P["DLT or NLT Oxygen Therapy Start time"]); ap(c, formName, f, "Oxygen saturation (%) level that led to the use of oxygen therapy", P["Oxygen saturation (%) level that led to the use of oxygen therapy"]); ap(c, formName, f, "Oxygen Therapy End date", P["Oxygen Therapy End date"]); ap(c, formName, f, "Oxygen Therapy End time", P["Oxygen Therapy End time"]); ap(c, formName, f, "Oxygen Therapy Start date", P["Oxygen Therapy Start date"]); ap(c, formName, f, "Oxygen Therapy Start time", P["Oxygen Therapy Start time"]); return c; },
    "Past obstetric complications": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "past obstetric complications other specify", P["past obstetric complications other specify"]); ne(c, f, "Past obstetric complications"); return c; },
    "Phototherapy Administered?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Phototherapy End date", P["Phototherapy End date"]); ap(c, formName, f, "Phototherapy Start date", P["Phototherapy Start date"]); return c; },
    "Place of ANC Visit": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Place of ANC Visit other", P["Place of ANC Visit other"]); return c; },
    "Place of delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If outborn - where?", P["If outborn - where?"]); ap(c, formName, f, "Referring health facility", P["Referring health facility"]); return c; },
    "Placenta Complete": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If No, amount apparently missing", P["If No, amount apparently missing"]); return c; },
    "Raptured": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Meconium", P["Meconium"]); return c; },
    "Renal function n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "BUN inv n", P["BUN inv n"]); ap(c, formName, f, "CR inv n", P["CR inv n"]); return c; },
    "Renal Function test": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "BUN", P["BUN"]); ap(c, formName, f, "Creatinine", P["Creatinine"]); return c; },
    "Resuscitation in delivery room": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If Resuscitated, tick what was done", P["If Resuscitated, tick what was done"]); return c; },
    "RH ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Anti D given ref", P["Anti D given ref"]); ap(c, formName, f, "COOMB’S test ref", P["COOMB’S test ref"]); return c; },
    "Second Reason for Admission": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other - specify (Second):", P["If other - specify (Second):"]); return c; },
    "Serum electrolyte": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Ca inv n", P["Ca inv n"]); ap(c, formName, f, "Cl inv n", P["Cl inv n"]); ap(c, formName, f, "K inv n", P["K inv n"]); ap(c, formName, f, "Na inv n", P["Na inv n"]); ap(c, formName, f, "P inv n", P["P inv n"]); return c; },
    "Sign of respiratory distress": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Specify other sign of respiratiory distress n", P["Specify other sign of respiratiory distress n"]); return c; },
    "Significant events during current or previous pregnancy": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Other significant events during current or previous pregnancy", P["Other significant events during current or previous pregnancy"]); ne(c, f, "Significant events during current or previous pregnancy"); return c; },
    "Stool kmc f": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Stool color", P["Stool color"]); return c; },
    "Sub-Categories of Congenital Malformations n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other congenital cause/diagnosis - specify n", P["If other congenital cause/diagnosis - specify n"]); return c; },
    "Sub-Categories of Congenital Malformations(secondary):": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other congenital cause/diagnosis - specify(secondary):", P["If other congenital cause/diagnosis - specify(secondary):"]); return c; },
    "Sub-Categories of Infection n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other infection cause/diagnosis - specify n", P["If other infection cause/diagnosis - specify n"]); return c; },
    "Sub-Categories of Infection(secondary):": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Culture Positive Organism(secondary):", P["Culture Positive Organism(secondary):"]); ap(c, formName, f, "If other infection cause/diagnosis - specify(secondary):", P["If other infection cause/diagnosis - specify(secondary):"]); return c; },
    "Sub-Categories of Intrapartum-Related n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other intrapartum-related cause/diagnosis - specify n", P["If other intrapartum-related cause/diagnosis - specify n"]); return c; },
    "Sub-Categories of Intrapartum-Related(secondary):": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other intrapartum-related cause/diagnosis - specify(secondary):", P["If other intrapartum-related cause/diagnosis - specify(secondary):"]); return c; },
    "Sub-Categories of Prematurity n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other prematurity cause/diagnosis - specify n", P["If other prematurity cause/diagnosis - specify n"]); return c; },
    "Sub-Categories of Prematurity(secondary):": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other prematurity cause/diagnosis - specify(secondary):", P["If other prematurity cause/diagnosis - specify(secondary):"]); return c; },
    "Temperature measured in (°C) or (°F)?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Temperature", P["Temperature"]); ap(c, formName, f, "Temperature on admission (°F):", P["Temperature on admission (°F):"]); return c; },
    "Third Reason for Admission": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If other - specify (Third):", P["If other - specify (Third):"]); return c; },
    "Thrombosis Observed": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If Yes Thrombosis, describe", P["If Yes Thrombosis, describe"]); return c; },
    "Transfusion given?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Transfusion date", P["Transfusion date"]); return c; },
    "TT Vaccine n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "number of tt doses", P["number of tt doses"]); return c; },
    "TT vaccine ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If yes, number of doses ref", P["If yes, number of doses ref"]); return c; },
    "Twin": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Twin A FHB", P["Twin A FHB"]); ap(c, formName, f, "Twin A Presentation", P["Twin A Presentation"]); ap(c, formName, f, "Twin B FHB", P["Twin B FHB"]); ap(c, formName, f, "Twin B Presentation", P["Twin B Presentation"]); return c; },
    "Type of Diabetes": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "What Type of Pre-Existing Diabetes", P["What Type of Pre-Existing Diabetes"]); return c; },
    "Type of feeding": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "TF ordered total/intake (ml/kg/day)", P["TF ordered total/intake (ml/kg/day)"]); return c; },
    "Urinalysis": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Bacteria", P["Bacteria"]); ap(c, formName, f, "Ketone", P["Ketone"]); ap(c, formName, f, "Leucocyte esterase", P["Leucocyte esterase"]); ap(c, formName, f, "Nitrate", P["Nitrate"]); ap(c, formName, f, "Protein", P["Protein"]); ap(c, formName, f, "Sugar", P["Sugar"]); ap(c, formName, f, "WBC urinalysis", P["WBC urinalysis"]); return c; },
    "Urine": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Number of wet diaper", P["Number of wet diaper"]); return c; },
    "Uterine Contractions in 10 min": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Duration", P["Duration"]); ap(c, formName, f, "Frequency", P["Frequency"]); return c; },
    "VDRL n": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Treatment", P["Treatment"]); return c; },
    "VDRL ref": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "date completed ref", P["date completed ref"]); ap(c, formName, f, "VDRL Treatment ref", P["VDRL Treatment ref"]); return c; },
    "Vomiting": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Color of Vomiting", P["Color of Vomiting"]); return c; },
    "Vomiting kmc f": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If present frequency", P["If present frequency"]); return c; },
    "Was the patient given a follow-up appointment": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Appointment date", P["Appointment date"]); ap(c, formName, f, "Place of follow up", P["Place of follow up"]); ap(c, formName, f, "Reason for follow up", P["Reason for follow up"]); return c; },
    "weight (Change)": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Changed weight", P["Changed weight"]); return c; },
    "What method was used to measure gestational age": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "If postnatal clinical gestational assessment - which method", P["If postnatal clinical gestational assessment - which method"]); return c; },
    "Delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Delivery Details", P["Delivery Details"]); ap(c, formName, f, "Instrument Used", P["Instrument Used"]); ap(c, formName, f, "Instrumental Delivery Outcome", P["Instrumental Delivery Outcome"]); ap(c, formName, f, "Newborn Complications", P["Newborn Complications"]); ap(c, formName, f, "Prerequisite during application", P["Prerequisite during application"]); return c; },
    "Newborn Information": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Newborn 2 Information", P["Newborn 2 Information"]); ap(c, formName, f, "Newborn 3 Information", P["Newborn 3 Information"]); ap(c, formName, f, "Newborn 4 Information", P["Newborn 4 Information"]); return c; },
    "What units is blood sugar measured in": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Blood sugar concentration on admission (mg/dL):", P["Blood sugar concentration on admission (mg/dL):"]); ap(c, formName, f, "Blood sugar concentration on admission (mmol/L):", P["Blood sugar concentration on admission (mmol/L):"]); return c; },
    "Newborn Immunizations and Interventions": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Newborn Immunizations and Interventions"); return c; },
    "Newborn Immunizations and Interventions newborn 2": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Newborn Immunizations and Interventions newborn 2"); return c; },
    "Newborn Immunizations and Interventions newborn 3": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Newborn Immunizations and Interventions newborn 3"); return c; },
    "Newborn Immunizations and Interventions newborn 4": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Newborn Immunizations and Interventions newborn 4"); return c; },
    "Provisions at the ANC": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Provisions at the ANC"); return c; },
    "Supplement kmc f": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Supplement kmc f"); return c; },
    "Uterotonics given": function (formName, f) { var c = { show: [], hide: [] }; ne(c, f, "Uterotonics given"); return c; }
  };
})();
