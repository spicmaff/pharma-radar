"""Bounded deterministic molecular/sequence tools. Run in isolated scientific venv.
Descriptive computations only; no pharmacological efficacy, identity across salts,
clinical equivalence or FTO inferred from a similarity score."""
import json,sys,hashlib,math,re,base64
from rdkit import Chem,rdBase,DataStructs
from rdkit.Chem import rdFingerprintGenerator,Descriptors,rdFMCS,AllChem,rdMolAlign,rdMolDescriptors,rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D
from Bio.Align import PairwiseAligner,substitution_matrices
import Bio

def mol(v):
    if not isinstance(v,str) or not 1<=len(v)<=3000:raise ValueError("SMILES size")
    m=Chem.MolFromSmiles(v)
    if m is None or m.GetNumAtoms()>300:raise ValueError("SMILES invalid or atom bound")
    return m

def describe(m):
    m2=Chem.Mol(m);rdDepictor.Compute2DCoords(m2)
    draw=rdMolDraw2D.MolDraw2DCairo(600,280);draw.DrawMolecule(m2);draw.FinishDrawing()
    return {"png_base64":base64.b64encode(draw.GetDrawingText()).decode("ascii"),"canonical_smiles":Chem.MolToSmiles(m,isomericSmiles=True),"inchi_key":Chem.MolToInchiKey(m),
      "formula":rdMolDescriptors.CalcMolFormula(m),"molecular_weight":Descriptors.MolWt(m),
      "logp":Descriptors.MolLogP(m),"tpsa":rdMolDescriptors.CalcTPSA(m),
      "hbd":rdMolDescriptors.CalcNumHBD(m),"hba":rdMolDescriptors.CalcNumHBA(m),
      "fragments":len(Chem.GetMolFrags(m)),"stereocenters":Chem.FindMolChiralCenters(m,includeUnassigned=True),
      "formal_charge":Chem.GetFormalCharge(m)}

def run(b):
    op=b["op"]
    if op in ("describe","compare","conformers"):
        a=mol(b["smiles"]);out={"molecule":describe(a),"warnings":["Calculated from submitted structure, not authenticated product identity."]}
        if op=="compare":
            c=mol(b["other_smiles"]);fp=rdFingerprintGenerator.GetMorganGenerator(radius=2,fpSize=2048,includeChirality=True)
            mcs=rdFMCS.FindMCS([a,c],timeout=5,ringMatchesRingOnly=True,completeRingsOnly=True,matchValences=True)
            out.update(other=describe(c),tanimoto=float(DataStructs.TanimotoSimilarity(fp.GetFingerprint(a),fp.GetFingerprint(c))),
                 fingerprint="Morgan radius=2 size=2048 chirality=true",mcs={"atoms":mcs.numAtoms,"bonds":mcs.numBonds,"smarts":mcs.smartsString,"canceled":mcs.canceled})
        if op=="conformers":
            # 3D descriptive comparison of conformers of the SAME molecule.
            if a.GetNumAtoms()>120:raise ValueError("Conformer atom bound")
            h=Chem.AddHs(a);params=AllChem.ETKDGv3();params.randomSeed=20261205;params.numThreads=1
            ids=list(AllChem.EmbedMultipleConfs(h,numConfs=5,params=params))
            if not ids:raise ValueError("Embedding failed")
            method="MMFF94" if AllChem.MMFFHasAllMoleculeParams(h) else "UFF" if AllChem.UFFHasAllMoleculeParams(h) else None
            if not method:raise ValueError("No force-field parameters")
            values=AllChem.MMFFOptimizeMoleculeConfs(h,numThreads=1,maxIters=300) if method=="MMFF94" else AllChem.UFFOptimizeMoleculeConfs(h,numThreads=1,maxIters=300)
            best=min(range(len(values)),key=lambda i:values[i][1]);ref=ids[best]
            out.update(force_field=method,seed=20261205,conformers=[{"id":int(cid),"convergence_code":int(v[0]),"energy":float(v[1]),
                "rmsd_to_lowest_energy_angstrom":float(rdMolAlign.GetBestRMS(h,h,prbId=int(cid),refId=int(ref),maxMatches=1000)) if cid!=ref else 0.0} for cid,v in zip(ids,values)])
            out["warnings"].append("Predicted conformer energies and RMSD are not observed bound structures or clinical evidence.")
        return out
    if op=="sequence":
        a,bseq=b["sequence"].upper().strip(),b["other_sequence"].upper().strip()
        if not (1<=len(a)<=3000 and 1<=len(bseq)<=3000 and re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWY]+",a) and re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWY]+",bseq)):
            raise ValueError("Protein sequence must contain 1–3000 standard residues")
        align=PairwiseAligner();align.mode="global";align.substitution_matrix=substitution_matrices.load("BLOSUM62");align.open_gap_score=-10;align.extend_gap_score=-.5
        best=align.align(a,bseq)[0];counts=best.counts();length=best.length
        return {"method":"global BLOSUM62; gap open -10 extend -0.5","length_a":len(a),"length_b":len(bseq),
            "alignment_length":length,"identities":int(counts.identities),"mismatches":int(counts.mismatches),"gaps":int(counts.gaps),
            "identity_fraction":counts.identities/length,"score":float(best.score),"alignment":str(best)[:16000],
            "warnings":["Sequence similarity does not establish functional or clinical equivalence."]}
    raise ValueError("Unsupported operation")
def main():
    try:
        raw=sys.stdin.buffer.read(20001)
        if len(raw)>20000:raise ValueError("Input bound")
        b=json.loads(raw);o=run(b)
        print(json.dumps({"status":"calculated","tool":"universal_molecular","rdkit":rdBase.rdkitVersion,"biopython":Bio.__version__,"input_sha256":hashlib.sha256(raw).hexdigest(),"result":o},allow_nan=False))
    except Exception as e:
        print(json.dumps({"status":"rejected","reason":type(e).__name__+": "+str(e)[:250]}))
if __name__=="__main__":main()
