# Security and privacy

Use the repository's private vulnerability reporting channel when enabled. A private maintainer address is pending. Until one is available, request a private contact without disclosing details publicly. Include versions, impact and a minimal synthetic reproduction through the private channel.

Never submit credentials, real records, raw production files or private paths. Work with trusted, bounded local files. The reader does not execute macros or recalculate formulas. Large compressed workbooks, high-cardinality data and large YAML documents can exhaust resources. Apply file and process limits when accepting files from others.

Header- and value-shape rules are a precaution. They cannot classify every identifier or infer the contents of unrelated columns; declare domain-specific sensitive columns explicitly. Values are processed in memory. File names, sheet names, column names, metric metadata, non-sensitive group keys and aggregates appear in reports. Keep sensitive information out of those fields. Restrict report access, review exports and remove temporary files when no longer needed. Input digests identify file versions and provide no encryption.
