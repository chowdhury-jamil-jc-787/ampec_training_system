# Product research and design decisions

Five established workplace learning platforms were studied using their public product documentation and feature pages. This is a functional benchmark, not a claimed objective market ranking or reverse-engineering of private product code.

| Reference platform | Observed capability | Implementation in Ampec Learning |
|---|---|---|
| Microsoft Viva Learning | Personal learning assignments, progress, completion history and timely notifications | My Training, progress overview, personal learning journey, email delivery queue |
| TalentLMS | Multimedia courses, mass actions, assessments and certificates | Versioned material library, bulk employee/department assignments, quiz authoring and certificate records |
| Docebo | Centralised learning administration, compliance reporting, automation | QA workspace, revision-specific training records, reporting and scheduled reminders |
| Moodle Workplace | Recurring certifications, organisational hierarchy, dynamic rules, report building | Departments, competency requirements, optional refresher cycles and Excel exports |
| Absorb LMS | Distinct learner, manager, reviewer and admin experiences | Permission-filtered navigation, independent trainer review, learner-owned assignments |

## Sources

- Microsoft Viva Learning, progress tracking: https://support.microsoft.com/en-us/viva/learning/track-progress-in-viva-learning
- Microsoft Viva, employee learning: https://www.microsoft.com/en-us/microsoft-viva/learning-and-knowledge-management
- TalentLMS, feature overview: https://www.talentlms.com/features
- Docebo, enterprise learning: https://www.docebo.com/solutions/enterprise-learning-management/
- Moodle Workplace documentation: https://docs.moodle.org/503/en/Workplace
- Absorb LMS overview: https://support.absorblms.com/hc/en-us/articles/29830065738003-Absorb-LMS-Overview
- Django deployment checklist: https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/
- cPanel Application Manager: https://docs.cpanel.net/cpanel/software/application-manager/

## Ampec Precision design (V3)

- Official company website: https://www.ampec.com.au/ — Ampec's cable harness, box build, manufacturing and engineering focus informs the industrial connector scene.
- Microsoft Fluent 2 spinner guidance: https://fluent2.microsoft.design/components/web/react/core/spinner/usage — center the loading indicator in the affected region and tie its duration to the actual request.
- The original Ampec logo is extracted from the supplied Code of Conduct DOCX header, stored as `static/img/ampec-logo.jpg`; the compact symbol is cropped from that same asset. Confirm approved current brand artwork before external publication.

The blue-and-yellow visual system is an original interpretation of Ampec's identity. The 3D connector is illustrative procedural geometry, not an exact engineering model of a product sold by Ampec. Native WebGL and a CPU canvas renderer share the geometry; both support real-time rotation and perspective. No external library or runtime CDN is necessary. The animation pauses off screen, respects reduced motion, and uses adaptive rendering. The desktop login form occupies the right side; mobile puts the form first. The centered navigation loader follows the real fetch lifecycle, with error recovery and history support. The UI uses self-contained CSS, native JavaScript and Django templates rather than introducing a separate frontend project.

## Source documents

The five supplied originals are retained in `seed_materials/` and imported as unpublished drafts. For the three DOCX files, PDF reading copies were generated locally; verify their layout against the originals before publishing. Method, release date, suggested competency and quiz questions must be confirmed by Sidney. The two signed policy footer release dates differ from their signature dates. Chemical Purchasing selects both Read and Understood and Class Room Training; its draft acknowledgement alone is insufficient if both requirements apply. The scanned policy PDFs are not automatically interpreted to generate quizzes. The original Excel workbook is not bundled, since it contains employee information; upload your original through the authenticated migration screen.
