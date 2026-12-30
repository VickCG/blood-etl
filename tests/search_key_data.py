"""Hand-written search keys that the TypeScript reference and the engine must both give."""

SEARCH_KEY_CASES = [
    ("accents", "H\u1ed3ng Tr\u00e0 Ng\u00f4 Gia", "h\u1ed3ng tr\u00e0 ng\u00f4 gia", "hong tra ngo gia"),
    ("combining-marks", "Ho\u0302\u0300ng Tra\u0300", "h\u1ed3ng tr\u00e0", "hong tra"),
    ("stroked-d", "\u0110\u1eadm \u0110\u00e0 \u0111\u01b0\u1eddng", "\u0111\u1eadm \u0111\u00e0 \u0111\u01b0\u1eddng", "dam da duong"),
    ("no-break-space", "12\u00a0L\u00fd\u00a0Qu\u1ed1c S\u01b0", "12 l\u00fd qu\u1ed1c s\u01b0", "12 ly quoc su"),
    ("multiple-spaces", "  Kiot   12 \t ch\u1ee3  ", "kiot 12 ch\u1ee3", "kiot 12 cho"),
    ("mixed-case", "PH\u00ca La GI\u1ea2NG v\u00f5", "ph\u00ea la gi\u1ea3ng v\u00f5", "phe la giang vo"),
    ("punctuation", "3/2 \u0110\u01b0\u1eddng 3/2, P.4 - (T\u1ea7ng 2)", "3/2 \u0111\u01b0\u1eddng 3/2, p.4 - (t\u1ea7ng 2)", "3/2 duong 3/2, p.4 - (tang 2)"),
    ("leading-zeros", "007 L\u00f4 009", "007 l\u00f4 009", "007 lo 009"),
    ("other-script", "\ud55c\uae00 Caf\u00e9", "\ud55c\uae00 caf\u00e9", "\ud55c\uae00 cafe"),
]
