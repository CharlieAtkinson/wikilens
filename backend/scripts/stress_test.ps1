$ApiBase = "https://wikilens-api.onrender.com/api/v1"
# For local testing instead, uncomment the line below:
# $ApiBase = "http://127.0.0.1:8000/api/v1"

$ErrorActionPreference = "Continue"

Write-Host "`n=== WikiLens Live Edge-Case & Stress Test Suite ===" -ForegroundColor Cyan
Write-Host "Target API: $ApiBase`n" -ForegroundColor DarkGray

# 1. Warm up Render container (handles free-tier cold start if asleep)
try {
    $health = Invoke-RestMethod -Uri ($ApiBase -replace "/api/v1$", "/health") -Method Get -TimeoutSec 90
    Write-Host "[PASS] Health check: $($health | ConvertTo-Json -Compress)" -ForegroundColor Green
} catch {
    Write-Host "[WARN] Health endpoint check: $($_.Exception.Message)" -ForegroundColor Yellow
}

# 2. Negative Ingestion Edge Cases (Disambiguation & 404 Not Found)
$negativeIngests = @(
    @{ Label = "Disambiguation Page"; Topic = "Mercury"; ExpectedStatus = 422 },
    @{ Label = "Non-Existent Gibberish"; Topic = "Zxqvbnm123456"; ExpectedStatus = 404 }
)

foreach ($case in $negativeIngests) {
    Write-Host "`n--- Test: $($case.Label) ('$($case.Topic)') ---" -ForegroundColor Yellow
    $body = @{ topic = $case.Topic; include_linked_articles = 0 } | ConvertTo-Json
    try {
        $null = Invoke-RestMethod -Uri "$ApiBase/ingest" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 30
        Write-Host "[FAIL] Expected HTTP $($case.ExpectedStatus), but request succeeded." -ForegroundColor Red
    } catch {
        $statusCode = [int]$_.Exception.Response.StatusCode
        if ($statusCode -eq $case.ExpectedStatus) {
            Write-Host "[PASS] Returned expected HTTP $statusCode" -ForegroundColor Green
        } else {
            Write-Host "[FAIL] Expected HTTP $($case.ExpectedStatus), got HTTP $statusCode" -ForegroundColor Red
        }
    }
}

# 3. Positive Ingestion + Grounded Q&A Edge Cases
$qaSuite = @(
    @{
        Label = "Exact Technical Code (BM25)"
        Topic = "Apollo 11"
        Linked = 0
        Question = "What caused Program Alarm 1202 during descent?"
        ExpectAbstain = $false
    },
    @{
        Label = "Short Pronoun Expansion"
        Topic = "Apollo 11"
        Linked = 0
        Question = "What year was it?"
        ExpectAbstain = $false
    },
    @{
        Label = "Typo Fallback + Infobox Extraction"
        Topic = "Manchester Unted"
        Linked = 0
        Question = "Who is captain?"
        ExpectAbstain = $false
    },
    @{
        Label = "Plural Pronoun + Multi-Section"
        Topic = "Manchester United"
        Linked = 0
        Question = "Where do they play?"
        ExpectAbstain = $false
    },
    @{
        Label = "Out-of-Domain Abstention Gate"
        Topic = "CRISPR gene editing"
        Linked = 0
        Question = "What is the recipe for sourdough bread?"
        ExpectAbstain = $true
    },
    @{
        Label = "Multi-Article Linked Graph Crawl"
        Topic = "Byzantine Empire"
        Linked = 1
        Question = "Who founded Constantinople and what was its earlier name?"
        ExpectAbstain = $false
    }
)

foreach ($test in $qaSuite) {
    Write-Host "`n--- Test: $($test.Label) ---" -ForegroundColor Yellow
    Write-Host "Topic: '$($test.Topic)' | Question: '$($test.Question)'" -ForegroundColor DarkGray

    $ingestBody = @{
        topic = $test.Topic
        include_linked_articles = $test.Linked
    } | ConvertTo-Json

    try {
        $ingestRes = Invoke-RestMethod -Uri "$ApiBase/ingest" -Method Post -ContentType "application/json" -Body $ingestBody -TimeoutSec 60
        Write-Host "Indexed: '$($ingestRes.topic)' (Rev #$($ingestRes.revision_id), $($ingestRes.child_chunks_count) chunks, cached=$($ingestRes.cached))" -ForegroundColor Cyan

        $chatBody = @{
            question = $test.Question
            topic_filter = $ingestRes.topic
        } | ConvertTo-Json

        $chatRes = Invoke-RestMethod -Uri "$ApiBase/chat" -Method Post -ContentType "application/json" -Body $chatBody -TimeoutSec 60

        $topScore = [math]::Round($chatRes.diagnostics.top_rerank_score, 4)
        $abstained = [bool]$chatRes.abstained
        $verifiedCount = ($chatRes.citations | Where-Object { $_.verified -eq $true }).Count
        $totalCitations = $chatRes.citations.Count

        $statusTag = if ($abstained -eq $test.ExpectAbstain) { "[PASS]" } else { "[FAIL]" }
        $color = if ($abstained -eq $test.ExpectAbstain) { "Green" } else { "Red" }

        Write-Host "$statusTag Abstained=$abstained (Expected=$($test.ExpectAbstain)) | TopRerank=$topScore | Citations=$verifiedCount/$totalCitations verified | Total=$($chatRes.total_ms)ms" -ForegroundColor $color
        Write-Host "Answer: $($chatRes.answer)" -ForegroundColor White
    } catch {
        Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    }

    # Respect Cohere trial tier limit (10 rerank calls/min)
    Start-Sleep -Seconds 7
}

Write-Host "`n=== Stress Test Complete ===" -ForegroundColor Cyan