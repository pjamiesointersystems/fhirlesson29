## Section on how to use REDIS

### WHen using Redis need to start it up with Docker
docker run -p 6379:6379 --name redis -d redis:7
### to access the redis container and inspect the keys
docker exec -it redis bash
### once inside the container, start the redis cli
redis-cli
### verify redis is running by typing `ping` you should see `pong`
### get all the keys
KEYS facade3:*
### to see what a particular key is storing
GET <that-key>


# Lesson 29 – FHIR Facades

Welcome to **Lesson 29** of the FHIR Application Development Course.  
This lesson introduces the concept of **FHIR Facades**, why they matter, and how to implement them using modern web frameworks such as **FastAPI**, along with caching and capability statements.

---

## 📖 What is a FHIR Facade?

A **FHIR Facade** is a layer that exposes a **FHIR REST API** while your **system of record** remains non-FHIR (e.g., SQL schemas, HL7 v2 feeds, proprietary APIs). The facade **translates requests and responses** between FHIR and native models at runtime.  

This is different from a **FHIR repository/server**, which persists resources in a FHIR-native store.  

**Key benefits of FHIR Facades:**
- Incremental adoption of FHIR without full system replacement.
- Standards-based interoperability with partners and apps.
- Cost-efficient and future-proof integration path.
- Shields consumers from internal complexity.

---

## 🏗️ Canonical Architectural Patterns

The slides cover several architectural strategies for facades:

1. **Storage-less (Direct Mapping)** – compute FHIR on demand, no new datastore.  
2. **Read-Optimized Cache** – use Redis or materialized views for faster reads.  
3. **Server-Backed Facade** – synchronize into a FHIR repository but retain facade layer.  
4. **Federated Facade** – aggregate data from multiple sources (EHR, claims, labs).  
5. **Hybrid Routing** – mix native FHIR storage for some resources with facade for others.  
6. **Event-Driven Materialization** – use streams (Kafka, HL7 v2) to project into FHIR resources.  

Each approach has its **trade-offs** in terms of performance, data governance, and complexity.

---

## ⚙️ Implementation with FastAPI

We use **FastAPI** as the demonstration framework due to its:  
- High performance and async support (via ASGI).  
- Automatic OpenAPI & Swagger documentation.  
- Pydantic validation against FHIR schemas.  
- Clean, concise syntax with minimal boilerplate.  

**Running the app (development mode):**
```bash
uvicorn app:app --reload
```
- `app:app` → (`module_name:FastAPI_instance`)  
- `--reload` → auto-reload on code changes  

---

## 🚀 Demos in This Lesson

This repo walks through several **hands-on demos**:

1. **Load Sample EMR Data**  
2. **Create a REST Server with FastAPI**  
3. **Build a Simple Patient Facade**  
4. **Add OperationOutcome for Error Handling**  
5. **Add Caching Using Redis**  
6. **Publish a CapabilityStatement**  

---

## 🗂️ Capability Statement

A **CapabilityStatement** describes what your facade can do.  
It is essential for:  
- Client documentation & transparency.  
- Setting boundaries (facades often only support subsets of FHIR).  
- Enabling app discovery in SMART on FHIR apps.  

Your API must expose `/metadata` so clients can understand limitations and supported interactions.

---

## 💡 Real-World Use Cases

- **Legacy EHR Integration** – InterSystems IRIS for Health facades in payer/provider workflows.  
- **National APIs** – NHS England GP Connect exposing GP data via facade-like APIs.  
- **Claims APIs** – CMS Blue Button 2.0 exposing Medicare claims data.  
- **SMART on FHIR Enablement** – VA Patient Health API supporting OAuth2 access without backend overhaul.  

---

## 📦 Repository Structure

```bash
fhirlesson29/
 ├── app/                  # FastAPI application code
 ├── data/                 # Sample EMR data
 ├── redis/                # Redis setup (for caching demo)
 ├── slides/               # Supporting slides
 └── README.md             # This file
```

---

## 🛠️ Prerequisites

- **Python 3.9+**  
- **FastAPI** and **Uvicorn**  
- **Redis** (for caching demo)  
- `fhir.resources` Python library  

Install dependencies:
```bash
pip install fastapi uvicorn redis fhir.resources
```

---

## 📚 References

- [HL7® FHIR® Standard](https://hl7.org/fhir/)  
- [FastAPI Documentation](https://fastapi.tiangolo.com/)  
- [Redis Documentation](https://redis.io/)  
- [InterSystems IRIS for Health](https://www.intersystems.com/iris-for-health/)  

---

## ✨ Author

**Patrick W. Jamieson, M.D.**  
Technical Product Manager  
[Intersystems](https://www.intersystems.com)  

