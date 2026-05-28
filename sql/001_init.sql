CREATE TABLE dbo.InvoiceCases (
    ConversationId NVARCHAR(255) NOT NULL PRIMARY KEY,
    MessageId NVARCHAR(255) NULL,
    Subject NVARCHAR(500) NULL,
    ReceivedAt DATETIME2 NOT NULL,
    SenderAddress NVARCHAR(320) NOT NULL,
    Status NVARCHAR(50) NOT NULL,
    StatusUpdatedAt DATETIME2 NOT NULL,
    SentToAddress NVARCHAR(320) NULL,
    SentAt DATETIME2 NULL,
    HasInvoice BIT NOT NULL DEFAULT 0,
    InvoiceClassificationJson NVARCHAR(MAX) NULL,
    LastCheckedAt DATETIME2 NULL
);

CREATE TABLE dbo.WorkerState (
    WorkerName NVARCHAR(100) NOT NULL PRIMARY KEY,
    LastSuccessfulRunAt DATETIME2 NULL,
    LastStartedAt DATETIME2 NULL,
    LastCompletedAt DATETIME2 NULL,
    LastError NVARCHAR(MAX) NULL
);
