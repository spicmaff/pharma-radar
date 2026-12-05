# Third-party notices

## Project source license

The original Pharma Radar software in this public release is made available under the GNU General Public License, version 3 only (GPL-3.0-only); see LICENSE. This grant applies only to original project materials for which the project has the right to grant it. It does not relicense third-party software, data, publications, trademarks or models.

## Separately installed software

Dependencies are not vendored in this repository. Their own copyright notices and licenses apply when they are obtained or distributed. Consult the license bundled with the exact installed version; this list is an orientation, not a substitute for those notices.

- Python: Python Software Foundation — https://docs.python.org/3/license.html
- Starlette and Uvicorn — https://github.com/Kludex/starlette and https://github.com/Kludex/uvicorn
- HTTPX — https://github.com/encode/httpx
- Model Context Protocol Python SDK — https://github.com/modelcontextprotocol/python-sdk
- Pydantic and jsonschema — https://github.com/pydantic/pydantic and https://github.com/python-jsonschema/jsonschema
- NumPy and SciPy — https://numpy.org/doc/stable/license.html and https://scipy.org/scipylib/license.html
- pypdf — https://github.com/py-pdf/pypdf
- RDKit and Biopython — https://github.com/rdkit/rdkit and https://biopython.org/
- Node.js and node-llama-cpp — https://nodejs.org/ and https://github.com/withcatai/node-llama-cpp
- PyTorch and Transformers — https://pytorch.org/ and https://github.com/huggingface/transformers

Exact Python dependency pins are recorded in requirements.lock, requirements-clinical.txt, requirements-regulatory.txt and the applicable optional environment files. This is not a complete SBOM of the separately installed transitive dependencies.

Model weights (including Qwen and E5), installed dependencies, credentials, runtime databases, and original source archives are not distributed. Model licenses and download conditions must be checked for the exact version independently of the project license.

## Data

See DATA_LICENSES.md for source-specific terms and exclusions. Names and marks of regulators, products and companies remain those of their respective holders. Mention does not imply affiliation or endorsement.

This public source snapshot intentionally omits internal and unqualified artifacts. Some tests and data-dependent execution paths need additional inputs and will not reproduce the private installation without them.
