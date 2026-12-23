# Security policy

Centrale is a single-user local tool. Run it on loopback with trusted repositories containing no sensitive material. See [the threat model](docs/security/threat-model.md) for boundaries and limitations.

## Reporting and review

Report suspected issues privately to the repository maintainer. Include affected revision, reproduction with synthetic data, impact and suggested mitigation. Avoid posting credentials or sensitive repository contents.

Treat reachable permission bypasses, credential exposure, unintended execution, unauthorized workspace access, and budget or scheduling enforcement failures as findings. Rate severity by demonstrated impact and reachable prerequisites. Critical covers broadly exploitable host compromise or credential theft, high covers substantial compromise, medium covers limited exposure or control bypass, and low covers minor hardening issues. Record uncertainty and verification gaps.

Do not file hypothetical attacks requiring a malicious local administrator as remotely exploitable. Document realistic local abuse separately. Test rejected requests before accepting new actions. Review changes to provider arguments, workspace validation, prompts, persistence and permissions closely. Never include real secrets in reports.
