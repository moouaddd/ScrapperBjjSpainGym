# 🥋 BJJ Spain Data Project

## 🎯 Objective
Build a clean and reliable local database of Brazilian Jiu Jitsu academies in Spain using Atlas BJJ as the ONLY data source.

---

## 🔥 Core Rule (CRITICAL)
- Use ONLY Atlas BJJ data
- DO NOT use Google Places API
- DO NOT scrape HTML if API is available
- DO NOT invent or simulate data

---

## 🌐 Data Source

Atlas BJJ API endpoint:

https://atlas-bjj.com/api/gyms/viewport-lite

Parameters:

- north: 45.996
- south: 35.549
- east: 4.649
- west: -7.407
- country: ES

This covers all Spain.

---

## 📊 Expected Output

A CSV file:

atlas_bjj.csv

Fields:

- name
- city
- country
- lat
- lng

Optional (if available):
- address
- website

---

## ⚙️ System Requirements

- Python script using requests
- Handle HTTP errors and retries
- Validate JSON response
- Do not crash if fields are missing
- Print total number of gyms extracted

---

## 🧠 Code Guidelines

- Keep code SIMPLE and minimal
- Avoid overengineering
- Single responsibility per function
- Clear logging output

---

## 🚫 What NOT to do

- No Google APIs
- No multiple data sources
- No complex pipelines
- No unnecessary modules
- No assumptions about local files

---

## 🧪 Execution

Running:

python scraper.py

Must:

1. Call Atlas API
2. Parse JSON
3. Extract all gyms (~500+)
4. Save to CSV
5. Print total count

---
## 🔍 Self-Verification (CRITICAL)

Before returning the final result, the system MUST:

1. Verify that the API response was successfully parsed
2. Verify that gyms list is not empty
3. Verify that the CSV file is correctly written
4. Print total number of gyms extracted

If any error occurs:
- Fix the issue automatically
- Retry if needed
- Do NOT return broken code

The final output must be working and complete.


## ✅ Definition of Done

- CSV generated successfully
- ~500+ gyms saved
- No crashes
- Data comes only from Atlas API

---

## 🧠 Philosophy

Start simple:
1. Get the data
2. Save the data
3. Verify the data

Only after this, consider expansions.