from .limits import ScienceError


def calculate_molecule(payload):
    try:
        from rdkit import Chem, rdBase
        from rdkit.Chem import Crippen, Descriptors, rdDepictor, rdMolDescriptors
        from rdkit.Chem.Draw import rdMolDraw2D
    except ImportError as error:
        raise ScienceError("Molecular calculations are unavailable. Install RDKit to enable them.", 503) from error

    smiles = payload.get("smiles")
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
        raise ScienceError("The SMILES is invalid or contains unsupported atoms or more than 150 atoms.")
    canonical = Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=True)
    molecule = Chem.MolFromSmiles(canonical, options)
    rdDepictor.Compute2DCoords(molecule, canonOrient=True, forceRDKit=True)
    drawing = rdMolDraw2D.MolDraw2DSVG(420, 280)
    drawing.DrawMolecule(molecule)
    drawing.FinishDrawing()
    return {
        "canonicalSmiles": canonical,
        "formula": rdMolDescriptors.CalcMolFormula(molecule),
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
