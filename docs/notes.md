## Run Orthanc
```
sudo docker run -d \
  --name medbridge-orthanc \
  -p 8042:8042 \
  -p 4242:4242 \
  -e ORTHANC_USERNAME=orthanc \
  -e ORTHANC_PASSWORD=<set-your-own-password> \
  -v "$(pwd)/orthanc-data:/var/lib/orthanc/db" \
  orthancteam/orthanc
  ```

using `docker start medbridge-orthanc`


local host: `http://localhost:8042/`


## Databases 
* HAPI FHIR answers: What healthcare information do we have about this patient and examination?
* Orthanc answers: Where are the actual medical images?
* MedBridge PostgreSQL answers: What is happening inside our integration system?