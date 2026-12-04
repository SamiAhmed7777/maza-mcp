# The commitments

Every identifier in this bundle is named by its sha256. The preimages are held
privately by the operator and are not here.

| what | commitment |
|---|---|
| the fresh payee of the operator's own wallet | `sha256:a57d4c6288347ab8ebd3369870ab8a236d7302e8f08b0bc089caeca6fce38da7` |
| the one permitted source address for the restricted path | `sha256:3b86de1d765a307ccb77b6455f3d25003e5ddff1078dff67f31221afc946c4c3` |
| path A, the transaction the restricted path built and broadcast | `sha256:1d1a1a1786ab18a32b655df831c0c778cf306c01d13fbb7d8eba1e5c9b2938cc` |
| path B, the transaction the relay path relayed | `sha256:e23b422049e104109e75b1409883702cdccbc97c16f4c7b6fa1d96c603dc4473` |

| the transaction path A built and broadcast | `sha256:1d1a1a1786ab18a32b655df831c0c778cf306c01d13fbb7d8eba1e5c9b2938cc` |
| the transaction path B relayed | `sha256:e23b422049e104109e75b1409883702cdccbc97c16f4c7b6fa1d96c603dc4473` |

The payee commitments are the two entries named 'the fresh payee of the
operator's own wallet' above; path B's payee is a second, separate fresh
address.
