# Egress Intake

Egress Intake registers proposed release materials in a local internal catalog. Each record captures the UTF-8 file content, manifest, logical name, and revision. Different content registered under the same name and revision yields a different record ID. Re-registering identical inputs yields the same ID.

```sh
python3 intake.py --store .demo register examples harbor-relay 1
python3 intake.py --store .demo show RECORD_ID
python3 intake.py --store .demo read RECORD_ID overview.txt
```

The included example is fictional. The catalog is an internal intake tool. Files in it have yet to undergo an outbound release decision. It uses the Python standard library and a local directory.
