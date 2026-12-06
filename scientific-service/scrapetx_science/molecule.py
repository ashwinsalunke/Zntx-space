from .limits import ScienceError


def parse_smiles(smiles):
    try:
        from rdkit import Chem, rdBase
    except ImportError as error:
        raise ScienceError("Molecular calculations are unavailable. Install RDKit to enable them.", 503) from error
    if (not isinstance(smiles, str) or not 1 <= len(smiles) <= 1200
            or any(c.isspace() or not c.isascii() or not c.isprintable() for c in smiles)):
        raise ScienceError("Supply one SMILES string without spaces or annotations.")
    options = Chem.SmilesParserParams()
    options.allowCXSMILES = False
    options.parseName = False
    with rdBase.BlockLogs():
        molecule = Chem.MolFromSmiles(smiles, options)
    if (molecule is None or not 1 <= molecule.GetNumAtoms() <= 150
            or any(atom.GetAtomicNum() == 0 for atom in molecule.GetAtoms())):
        raise ScienceError("The SMILES is invalid or contains unsupported atoms, generic groups or more than 150 atoms.")
    return molecule


# Small, explicit inspection patterns. These labels report motif counts only.
GROUPS = {
    "Carboxylic acid": "[CX3](=O)[OX2H1]",
    "Ester": "[CX3](=O)[OX2][#6]",
    "Amide": "[CX3](=O)[NX3]",
    "Carbonyl": "[CX3]=[OX1]",
    "Alcohol": "[CX4][OX2H]",
    "Phenol": "[c][OX2H]",
    "Ether": "[#6;!$(C=O)][OX2][#6;!$(C=O)]",
    "Amine": "[NX3;!$(N[C,S,P]=[O,S,N]);!$(N[a])]",
    "Nitrile": "[CX2]#[NX1]",
    "Aromatic nitrogen": "[n]",
    "Halogen substituent": "[#6][F,Cl,Br,I]",
}


def calculate_molecule(payload):
    molecule = parse_smiles(payload.get("smiles"))
    from rdkit import Chem, rdBase
    from rdkit.Chem import Crippen, Descriptors, inchi, rdDepictor, rdMolDescriptors
    from rdkit.Chem.Draw import rdMolDraw2D

    canonical = Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=True)
    molecule = parse_smiles(canonical)
    rdDepictor.Compute2DCoords(molecule, canonOrient=True, forceRDKit=True)
    drawing = rdMolDraw2D.MolDraw2DSVG(420, 280)
    drawing.DrawMolecule(molecule)
    drawing.FinishDrawing()
    with rdBase.BlockLogs():
        standard_inchi = inchi.MolToInchi(molecule) if inchi.INCHI_AVAILABLE else ""
    result = {
        "canonicalSmiles": canonical,
        "formula": rdMolDescriptors.CalcMolFormula(molecule),
        "inchiKey": inchi.InchiToInchiKey(standard_inchi) if standard_inchi else None,
        "rdkitVersion": rdBase.rdkitVersion,
        "properties": [
            {"name": "Molar mass", "value": round(Descriptors.MolWt(molecule), 5), "unit": "g/mol", "method": "RDKit MolWt"},
            {"name": "Monoisotopic mass", "value": round(rdMolDescriptors.CalcExactMolWt(molecule), 6), "unit": "Da", "method": "RDKit CalcExactMolWt"},
            {"name": "Topological polar surface area", "value": round(rdMolDescriptors.CalcTPSA(molecule), 4), "unit": "Å²", "method": "RDKit CalcTPSA"},
            {"name": "Estimated logP", "value": round(Crippen.MolLogP(molecule), 4), "unit": "dimensionless", "method": "RDKit Wildman–Crippen MolLogP"},
            {"name": "Hydrogen bond donors", "value": rdMolDescriptors.CalcNumHBD(molecule), "unit": "count", "method": "RDKit CalcNumHBD"},
            {"name": "Hydrogen bond acceptors", "value": rdMolDescriptors.CalcNumHBA(molecule), "unit": "count", "method": "RDKit CalcNumHBA"},
        ],
        "svg": drawing.GetDrawingText(),
    }
    if payload.get("details") is not True:
        return result
    stereo = list(Chem.FindPotentialStereo(molecule))
    specified = sum(info.specified == Chem.StereoSpecified.Specified for info in stereo)
    fragments = len(Chem.GetMolFrags(molecule))
    return {
        **result,
        "connectivitySmiles": Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=False),
        "isomericSmiles": canonical, "inchi": standard_inchi or None,
        "fragments": fragments,
        "stereochemistry": {"specified": specified, "unassigned": len(stereo) - specified},
        "functionalGroups": [
            {"name": label, "count": len(matches)}
            for label, pattern in GROUPS.items()
            if (matches := molecule.GetSubstructMatches(Chem.MolFromSmarts(pattern), uniquify=True))
        ],
        "molfile": Chem.MolToMolBlock(molecule, includeStereo=True),
    }


def compare_molecules(payload):
    first, second = (parse_smiles(payload.get(name)) for name in ("first", "second"))
    from rdkit import DataStructs
    from rdkit.Chem import rdFingerprintGenerator

    generator = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048, includeChirality=True)
    return {
        "similarity": DataStructs.TanimotoSimilarity(generator.GetFingerprint(first), generator.GetFingerprint(second)),
        "method": "RDKit Tanimoto · Morgan radius 2 · 2048 bits · chirality included",
    }
