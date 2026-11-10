# MedBridge: A Simulated Hospital Integration Project

> **What this project does:** MedBridge connects a hospital-style order system, medical images, an AI tumor-segmentation model, and the systems that receive the results.
>
> **Important:** This is a simulation for learning and demonstrating technical skills. It is not a real hospital system and must not be described as a production deployment.

## 1. The project goal

Build a small, simulated hospital workflow that shows how different healthcare systems exchange information.

The complete workflow will be:

1. A doctor requests an imaging examination. The request arrives as an **HL7 v2 message** or a **FHIR resource**.
2. The medical image arrives in **DICOM** format.
3. The system connects the request to the correct imaging study.
4. The system sends the study to an AI service, which segments the tumor.
5. The AI service returns:
   - A **DICOM-SEG** file containing the tumor segmentation.
   - The calculated tumor volume.
   - Information about the AI model used.
6. The system sends the results back as **FHIR resources** and an **HL7 v2 ORU message**.
7. A medical image viewer displays the image and its segmentation.

In simple terms, the project connects the steps between a hospital order, a medical scan, an AI result, and a report.

### Why build it?

Some healthcare software jobs ask for experience with **HL7 v2**, **FHIR**, and healthcare data exchange. This project gives you a practical example to discuss and demonstrate.

The same type of integration layer could also be useful as a starting point for a future product, but this project alone does not prove that it is ready for use in a real hospital.

---

## 2. Build the integration before the AI model is ready

Do not wait until the deep-learning model is finished.

First, build the system around a clearly defined AI service. The service should accept a DICOM imaging study and return a DICOM-SEG file, the tumor volume, and model information.

Build it in two stages:

- **Stage 1 — Temporary AI model:** Use a simple placeholder, such as an intensity threshold, to test the complete workflow.
- **Stage 2 — Real AI model:** Replace the placeholder with nnU-Net, MONAI, or the model you eventually choose.

The rest of the integration system should not need major changes when you replace the placeholder.

This allows you to work on the hospital integration and the deep-learning model separately.

---

## 3. How the system will work

The system will contain several small services. Each one has a specific responsibility.

### Main components

| Component | What it does |
|---|---|
| **Synthea** | Creates fake patient records and FHIR data for testing. |
| **Mock HIS/RIS** | Acts like a hospital or radiology information system. It sends imaging orders and receives results. |
| **Modality simulator** | Acts like an MRI or CT scanner and sends medical images. |
| **Orthanc (PACS)** | Receives and stores DICOM images. It acts as the simulated hospital image archive. |
| **Integration service** | Connects the components, receives messages, matches orders to scans, and manages the workflow. |
| **AI inference service** | Processes the scan and returns the tumor segmentation and volume. It starts with a placeholder model. |
| **HAPI FHIR server** | Stores and provides the FHIR patient, order, imaging, and result records. |
| **Keycloak** | Handles authentication and access tokens. |
| **OHIF viewer** | Displays medical images and, eventually, the segmentation. |

### Workflow, step by step

1. Synthea creates synthetic patient records, which are loaded into the HAPI FHIR server.
2. The mock hospital system sends an imaging order to the integration service using **HL7 v2 ORM**.
3. The integration service checks the message and sends an acknowledgment (**ACK**) to the sender.
4. The integration service creates a FHIR **ServiceRequest** to represent the imaging order.
5. The modality simulator sends the DICOM study to Orthanc.
6. The integration service detects that the study has arrived and connects it to the correct order.
7. It creates a FHIR **ImagingStudy** record.
8. It sends the image to the AI inference service.
9. The AI service returns a DICOM-SEG file and a JSON result containing the tumor volume and model information.
10. The integration service stores the result as FHIR **Observation** and **DiagnosticReport** resources.
11. It sends an **HL7 v2 ORU** result message to the mock hospital system.
12. The image and segmentation can be opened in the OHIF viewer.

### How will an order be matched to an image?

Use the DICOM **Accession Number** (tag `0008,0050`) as the matching value.

The order and the imaging study should contain the same Accession Number. The integration service uses it to determine which scan belongs to which order.

This is a simplified version of an important part of radiology workflow. The project should also handle cases where the order and image arrive at different times.

---

## 4. Proposed technologies

These are the proposed tools. Before implementation, check their current documentation, supported versions, and installation instructions. Some package and plugin details in the original plan have not yet been verified.

| Area | Proposed tool | Purpose |
|---|---|---|
| Main programming language | Python 3.11 or later | Build the integration service. |
| API framework | FastAPI | Create the service's API endpoints. |
| HL7 v2 processing | `python-hl7` or `hl7apy` | Read and create HL7 v2 messages. |
| FHIR resources | `fhir.resources` | Work with FHIR data in Python. |
| FHIR server | HAPI FHIR JPA Server | Store and access FHIR resources. |
| PACS | Orthanc | Receive and store DICOM studies. |
| Medical image viewer | OHIF | View scans and segmentation results. |
| DICOM processing | `pydicom`, `pynetdicom`, and possibly `highdicom` | Read, send, and create DICOM objects. |
| Authentication | Keycloak | Manage authentication and access tokens. |
| Database | PostgreSQL | Store workflow information and processing status. |
| Background jobs | A simple worker; Redis is optional | Run tasks and retry failed work. |
| FHIR validation | Official HL7 FHIR Validator | Check whether FHIR resources follow the specification. |
| Containers | Docker Compose | Start the project's services together. |
| Automated testing | GitHub Actions | Run tests automatically when code changes. |
| FHIR version | FHIR R4 | The planned starting version; confirm that it matches the selected tools. |

Do not try to install and configure every tool at once. Start with the minimum services needed for the first working workflow.

---

## 5. What to build first

The project is divided into three levels. Finish the **MVP** before moving to the more advanced features.

### Level 1: MVP — The basic workflow

The MVP should prove that an order can enter the system, a scan can arrive, an AI result can be produced, and the result can be sent back.

- [ ] Start Orthanc, HAPI FHIR, the integration service, and the placeholder AI service using `docker compose up`.
- [ ] Generate synthetic patients with Synthea and load them into HAPI FHIR.
- [ ] Build an MLLP listener that receives HL7 v2 ORM messages.
- [ ] Validate incoming ORM messages and return an ACK.
- [ ] Convert each valid ORM order into a FHIR `ServiceRequest` linked to the correct patient.
- [ ] Send a sample DICOM study to Orthanc using the modality simulator.
- [ ] Detect when the study has arrived and match it to the order using the Accession Number.
- [ ] Create a FHIR `ImagingStudy` linked to the order.
- [ ] Send the study to the placeholder AI service.
- [ ] Generate a DICOM-SEG file and calculate the tumor volume.
- [ ] Save the volume in a FHIR `Observation`.
- [ ] Create a FHIR `DiagnosticReport` with status `preliminary`.
- [ ] Send an HL7 v2 ORU result message to the mock hospital system.

**MVP is complete when:** you can run one example from beginning to end and see the order, scan, segmentation result, and report move through the system.

### Level 2: Reliability and security

After the basic workflow works, make it more reliable and closer to how real healthcare software is engineered.

- [ ] **Prevent duplicate processing:** If the same study is received more than once, do not create duplicate results. Use the Study Instance UID and model version to identify a processing job.
- [ ] **Retry failed tasks:** If a service is temporarily unavailable, try again after increasing delays (backoff).
- [ ] **Keep permanently failed tasks:** Move tasks that still fail after several attempts to a dead-letter queue so they can be investigated.
- [ ] **Handle different arrival times:** The scan may arrive before the order, or the order may arrive before the scan.
- [ ] **Record model details:** Use FHIR `Provenance` and `Device` resources to record which model and version produced the result.
- [ ] **Record system activity:** Use FHIR `AuditEvent` to record important access and write operations.
- [ ] **Protect access:** Use OAuth2 through Keycloak to protect the integration API and FHIR access.
- [ ] **Improve logs:** Add structured logs and correlation IDs so you can follow one order through all services.
- [ ] **Add basic monitoring:** Provide a simple metrics endpoint.
- [ ] **Validate FHIR resources automatically:** Run the HL7 FHIR Validator as part of the CI workflow.
- [ ] **Document supported messages:** Write a conformance statement describing which HL7 v2 messages and FHIR resources the system accepts and sends.
- [ ] **Test failures:** Automate the failure scenarios listed in Section 7.

### Level 3: Optional advanced features

Only work on these after the MVP is complete and stable.

- [ ] Replace the placeholder with the real nnU-Net or MONAI model.
- [ ] Save an uncertainty map as an additional DICOM object and reference it in the report.
- [ ] Display the segmentation in the OHIF viewer.
- [ ] Notify other systems when a new result is ready, using FHIR Subscription or polling. Check the selected HAPI FHIR version's support first.
- [ ] Allow orders to arrive either through HL7 v2 or directly as FHIR `ServiceRequest` resources.
- [ ] Add a de-identification step before any data leaves the simulated hospital environment.

---

## 6. Suggested project folder structure

Keep the code organized by responsibility:

```text
medbridge/
├── README.md
├── docker-compose.yml
│
├── docs/
│   ├── architecture.md
│   ├── conformance-statement.md
│   ├── message-mappings.md
│   ├── failure-modes.md
│   └── decisions/
│
├── services/
│   ├── integration/
│   ├── inference/
│   └── simulators/
│       ├── ris_hl7/
│       └── modality/
│
├── fhir/
│   └── profiles-and-examples/
│
├── data/
│   ├── synthea-config/
│   └── README.md
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── failure/
│
└── .github/
    └── workflows/
        └── ci.yml
```

What goes where:

- `services/integration/`: the main integration application, MLLP listener, and background workers.
- `services/inference/`: the placeholder AI service first, followed by the real model.
- `services/simulators/`: programs that imitate the hospital order system and imaging scanner.
- `fhir/`: sample FHIR resources used during development and testing.
- `data/`: configuration and notes about test data.
- `tests/`: unit tests, tests of connected services, and failure tests.
- `docs/`: architecture, message mappings, supported features, and design decisions.

---

## 7. Tests: what should happen when something goes wrong?

These cases are important because the system should not only work when everything goes well. It should also respond safely when something fails.

| Situation | Expected behavior |
|---|---|
| The incoming HL7 v2 message is invalid | Return an error acknowledgment (AE or AR, as appropriate), record the problem, and do not create a FHIR resource. |
| The same order arrives twice | Recognize the duplicate and avoid creating a second `ServiceRequest`. |
| The scan arrives before its order | Keep the scan pending and match it when the order arrives. Apply a timeout if it never arrives. |
| The order arrives but no scan follows | Keep the order pending and raise an alert after a timeout. |
| The FHIR server is unavailable | Retry the operation; move it to the dead-letter queue if it continues to fail. |
| The AI service crashes | Mark the job as failed, retry it according to the retry policy, and escalate it if it still fails. |
| The same DICOM study is sent twice | Do not process the study twice. |
| A FHIR resource is invalid | Reject it, and record the validation error. |
| An OAuth token is missing or expired | Reject the request and record the security event. |

---

## 8. Data safety and ethics

- Use **synthetic patient records** from Synthea.
- For imaging, use public research datasets such as BraTS, or data you are permitted to use.
- Do not use real patient data in this public demonstration.
- Never send real patient information to public test servers.
- Check each dataset's license and data-use conditions before using or publishing it.
- Do not upload medical images to public FHIR testing services.

---

## 9. Suggested eight-week schedule

This is a suggested schedule, not a strict deadline. Adjust it to the time you can spend each week.

### Day 1 — Set up the project

1. Create the Git repository and a basic README.
2. Create the first `docker-compose.yml`.
3. Start Orthanc and HAPI FHIR locally and confirm that both are working.
4. Generate a few synthetic patients with Synthea and load them into HAPI FHIR.
5. Convert one BraTS case to DICOM using your existing conversion code, then send it to Orthanc.
6. Commit your work to Git.

**Target:** the basic environment is running.

### Week 1 — Receive HL7 v2 orders

- Learn the main HL7 v2 segments: `MSH`, `PID`, `PV1`, `ORC`, and `OBR`.
- Create a few example ADT and ORM messages.
- Build the MLLP listener.
- Return the correct ACK for each received message.
- Convert an ORM message into a FHIR `ServiceRequest`.
- Document the HL7-to-FHIR field mapping.

**Target:** the system can receive an order and represent it in FHIR.

### Week 2 — Receive scans and match them to orders

- Detect when a new study has arrived in Orthanc.
- Check the exact Orthanc event mechanism you will use; it may require a plugin or polling.
- Match the study to its order using the Accession Number.
- Create a FHIR `ImagingStudy`.
- Test both cases: order first and scan first.

**Target:** the system can connect an order to the correct scan, even if they arrive at different times.

### Week 3 — Connect the AI service

- Define the AI service input and output.
- Input: a DICOM imaging study.
- Output: a DICOM-SEG file and JSON containing the tumor volume and model details.
- Build the placeholder AI service.
- Generate a valid DICOM-SEG file.
- Calculate the tumor volume and check that the calculation uses the correct voxel spacing and units.

**Target:** a scan can be processed and produce a segmentation and volume result.

### Week 4 — Send results back

- Create a FHIR `Observation` for the tumor volume.
- Create a FHIR `DiagnosticReport` with status `preliminary`.
- Add `Provenance` and `Device` information.
- Choose the correct terminology codes for the volume observation. Verify them using a terminology source.
- Create the HL7 v2 ORU message.
- Build a mock RIS receiver to receive the result.

**Target:** the system can send the AI result back to the simulated hospital system.

### Week 5 — Make the workflow reliable

- Prevent duplicate processing.
- Add retries and a dead-letter queue.
- Add timeouts for pending orders and studies.
- Add structured logs and correlation IDs.
- Add basic metrics.
- Implement the failure tests from Section 7.

**Target:** common failures are handled and tested.

### Week 6 — Add security and validation

- Set up Keycloak and OAuth2.
- Add FHIR `AuditEvent` records.
- Add the HL7 FHIR Validator to the CI workflow.
- Write the conformance statement.

**Target:** access is protected and outgoing FHIR resources are checked automatically.

### Week 7 — Add the real model and viewer

- Replace the placeholder AI model with nnU-Net, MONAI, or the model that is ready.
- Connect OHIF to Orthanc through DICOMweb.
- Check that the segmentation can be viewed.
- Add uncertainty information if time allows.

**Target:** the workflow uses the real AI model and can display its result.

### Week 8 — Prepare the project for demonstration

- Complete the README.
- Add an architecture diagram and setup instructions.
- Record a short demonstration video (3–5 minutes).
- Prepare a technical write-up, such as a blog post or preprint draft.
- Tag the completed version as `v1.0.0`.

**Target:** another developer can run and understand the project.

---

## 10. How will you know the project is finished?

The project is ready for its first release when:

- A new developer can start the system with one command.
- They can follow a complete example: order → scan → AI segmentation → result → report.
- The automated tests pass.
- FHIR validation runs successfully in CI.
- The failure scenarios have passing tests.
- The documentation explains the architecture, message mappings, supported messages/resources, and known limitations.
- The README clearly states that this is a simulated hospital environment.

---

## 11. A practical daily routine

- Spend around 1.5–3 focused hours on the project when possible.
- Make small, regular Git commits.
- Use Friday to update the documentation and write a short progress note.
- Record important technical decisions in `docs/decisions/`. For each decision, write what you chose and why. These notes will also help you explain the project in interviews.

---

## 12. Possible CV descriptions

Use these only after you have implemented the features they describe. Do not claim features that are still planned.

**Project description:**

- Built a containerized simulated-hospital integration platform connecting HL7 v2, DICOM, and FHIR around an AI-based tumor-segmentation service.

**If you complete the reliability and security work:**

- Implemented duplicate-safe message processing, retry handling, a dead-letter queue, OAuth2 access control, and FHIR audit logging.

**If you complete automated validation:**

- Added automated validation of outgoing FHIR resources using the official HL7 validator and documented the system's supported messages and resources.

---

## 13. Main risks and how to manage them

| Risk | How to manage it |
|---|---|
| The project becomes too large | Finish the MVP before starting optional features. |
| The real AI model is not ready | Use the placeholder model so integration work can continue. |
| HL7 and FHIR standards feel overwhelming | Implement only the messages and resources listed in this plan. Document what is not supported. |
| Software versions change | Pin the versions you use and record them in the README. |
| Too many infrastructure services make the project difficult | Start with a simple PostgreSQL-backed worker. Add Redis or other services only if needed. |

---

## 14. Learning resources

The following are the resources listed in the original plan. Check their current documentation and URLs before relying on specific installation steps or features.

- **HL7 FHIR:** https://hl7.org/fhir/
- **SMART App Launch:** https://hl7.org/fhir/smart-app-launch/
- **HAPI FHIR:** https://hapifhir.io/
- **Synthea:** https://synthetichealth.github.io/synthea/
- **Orthanc Book:** https://orthanc.uclouvain.be/book/
- **OHIF Viewer:** https://ohif.org/
- **DICOM Standard:** https://www.dicomstandard.org/
- **IHE:** https://www.ihe.net/
- **HL7:** https://www.hl7.org/
- **nnU-Net:** Isensee et al., *Nature Methods*, 2021.
- **BraTS:** Bakas et al., arXiv:1811.02629 (confirm the reference before citing it).

---

## 15. Questions to answer before or during implementation

These questions may affect the design, especially if you later want to adapt the project for hospitals or develop it into a product.

1. **Hospital systems:** Which HIS, RIS, and PACS products do nearby hospitals use? Do they support HL7 v2, FHIR, DICOMweb, or only vendor-specific interfaces?
2. **Team responsibilities:** If friends are working with you, who will handle the viewer, backend integration, AI model, and clinical/regulatory research?
3. **Computing resources:** Which computer or server will be used to train and run the AI model?

You do not need to answer all of these before starting the MVP. Begin with the simulated workflow, then use what you learn to make the design more realistic.
